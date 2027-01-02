from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from sqlalchemy import func, select, text

from .. import schemas as s
from ..models import Approval
from .access import RECORD_READ_ROLES, require
from .dependencies import User, services
from .sessions import management_session

router = APIRouter()
TIMEZONE = "Asia/Hong_Kong"
ZONE = ZoneInfo(TIMEZONE)
OBJECT_LIMIT = 10

# Keep historical identities separate from mutable display labels. Do not rank
# anonymous denials or merge users with equal names.
USAGE = text("""
WITH totals AS (
 SELECT dim.dimension, dim.key, count(*) AS total,
        (array_agg(r.sender_name ORDER BY r.created_at DESC)
           FILTER (WHERE dim.dimension='sender' AND r.sender_name IS NOT NULL))[1] AS sender
 FROM sql_requests r
 CROSS JOIN LATERAL (VALUES
   ('app', r.app_id),
   ('group', CASE WHEN r.chat_type='group' THEN r.chat_id END),
   ('person', CASE WHEN r.chat_type='p2p' THEN r.sender_union_id END),
   ('sender', r.sender_union_id)
 ) dim(dimension,key)
 WHERE r.created_at>=:start AND r.created_at<:end AND dim.key IS NOT NULL
 AND (dim.dimension='app' OR r.token_id IS NOT NULL)
 GROUP BY dim.dimension,dim.key
), ranked AS (
 SELECT *, row_number() OVER (PARTITION BY dimension ORDER BY total DESC,key) AS pos
 FROM totals
)
SELECT dimension,key,total,coalesce(a.display_name,s.name,sender) AS label
FROM ranked t
LEFT JOIN gateway_apps a ON t.dimension='app' AND a.app_id=t.key
LEFT JOIN feishu_subjects s ON s.subject_type=t.dimension AND s.subject_id=t.key
WHERE pos<=10 ORDER BY dimension,pos
""")
LATENCY = text("""
SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY elapsed_ms),
       percentile_cont(0.95) WITHIN GROUP (ORDER BY elapsed_ms)
FROM sql_requests WHERE created_at>=:start AND created_at<:end
""")


BUCKET_COUNTS = text("""
    SELECT date_trunc(:granularity, timezone(:zone, created_at)) AS bucket,
           status, count(*) AS total
    FROM sql_requests
    WHERE created_at >= :start AND created_at < :end
    GROUP BY bucket, status
""")

OBJECT_COUNTS = text("""
    SELECT g.schema, g.object_name, count(DISTINCT r.request_id) AS request_count
    FROM sql_requests AS r
    CROSS JOIN LATERAL jsonb_array_elements_text(r.grant_ids) AS refs(grant_id)
    JOIN object_grants AS g ON g.id = refs.grant_id
    WHERE r.created_at >= :start AND r.created_at < :end AND r.status = 'succeeded'
    GROUP BY g.schema, g.object_name
    ORDER BY request_count DESC, g.schema, g.object_name
    LIMIT :limit
""")

CATEGORY_COUNTS = text("""
    SELECT COALESCE(NULLIF(a.category, ''), '未分类') AS category,
           count(*) AS total,
           count(*) FILTER (WHERE r.status = 'succeeded') AS succeeded,
           count(*) FILTER (WHERE r.status = 'failed') AS failed,
           count(*) FILTER (WHERE r.status = 'denied') AS denied,
           count(*) FILTER (WHERE r.status = 'executing') AS executing,
           count(*) FILTER (WHERE r.status = 'timed_out') AS timed_out,
           count(*) FILTER (WHERE r.status = 'cancelled') AS cancelled
    FROM sql_requests AS r
    LEFT JOIN gateway_apps AS a ON a.app_id = r.app_id
    WHERE r.created_at >= :start AND r.created_at < :end
    GROUP BY category
    ORDER BY total DESC, category
""")


@router.get("/dashboard", response_model=s.Dashboard)
def dashboard(
    request: Request, admin: User, range: s.DashboardRange = "last_7_days"
) -> s.Dashboard:
    require(admin, *RECORD_READ_ROLES)
    now = datetime.now(ZONE)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    days_back = {"today": 0, "yesterday": 1, "last_3_days": 2, "last_7_days": 6, "last_30_days": 29}
    start = today - timedelta(days=days_back[range])
    end = today if range == "yesterday" else today + timedelta(days=1)
    granularity: s.DashboardGranularity = "hour" if range in ("today", "yesterday") else "day"
    step = timedelta(hours=1) if granularity == "hour" else timedelta(days=1)
    bounds = {"start": start, "end": min(end, now)}

    with management_session(request) as session:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        grouped = (
            session.execute(BUCKET_COUNTS, {**bounds, "zone": TIMEZONE, "granularity": granularity})
            .mappings()
            .all()
        )
        objects = session.execute(OBJECT_COUNTS, {**bounds, "limit": OBJECT_LIMIT}).mappings().all()
        categories = session.execute(CATEGORY_COUNTS, bounds).mappings().all()
        usage = session.execute(USAGE, bounds).mappings().all()
        median, p95 = session.execute(LATENCY, bounds).one()
        pending = session.scalar(
            select(func.count())
            .select_from(Approval)
            .where(
                Approval.status == "pending",
                Approval.tenant_key == services(request).settings.feishu_tenant_key,
            )
        )

    counts: dict[str, int] = {"total": 0}
    buckets: dict[datetime, int] = {}
    for row in grouped:
        key = row["bucket"].replace(tzinfo=ZONE)
        buckets[key] = buckets.get(key, 0) + row["total"]
        counts[row["status"]] = counts.get(row["status"], 0) + row["total"]
        counts["total"] += row["total"]

    trend = []
    bucket = start
    while bucket < end:
        trend.append(s.DashboardBucket(start=bucket, total=buckets.get(bucket, 0)))
        bucket += step

    return s.Dashboard(
        start=start,
        end=bounds["end"],
        median_ms=median,
        p95_ms=p95,
        usage=[s.UsageRank.model_validate(dict(r)) for r in usage],
        timezone=TIMEZONE,
        granularity=granularity,
        counts=s.DashboardCounts(**counts),
        pending_approvals=pending or 0,
        trend=trend,
        categories=[s.DashboardCategory.model_validate(dict(row)) for row in categories],
        objects=[s.DashboardObject.model_validate(dict(row)) for row in objects],
    )
