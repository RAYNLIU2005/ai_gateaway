from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from sqlalchemy import func, select, text

from .. import schemas as s
from ..models import Approval
from .common import RECORD_READ_ROLES, User, management_session, require, services

router = APIRouter()
TIMEZONE = "Asia/Hong_Kong"
ZONE = ZoneInfo(TIMEZONE)
OBJECT_LIMIT = 10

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
    WHERE r.created_at >= :start AND r.created_at < :end AND r.status <> 'denied'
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
    days_back = {"today": 0, "yesterday": 1, "last_7_days": 6, "last_30_days": 29}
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
        timezone=TIMEZONE,
        granularity=granularity,
        counts=s.DashboardCounts(**counts),
        pending_approvals=pending or 0,
        trend=trend,
        categories=[s.DashboardCategory.model_validate(dict(row)) for row in categories],
        objects=[s.DashboardObject.model_validate(dict(row)) for row in objects],
    )
