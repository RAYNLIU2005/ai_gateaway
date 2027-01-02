from typing import Annotated

from fastapi import APIRouter, Query, Request
from psycopg import sql
from sqlalchemy import text

from .. import schemas as s
from ..errors import found
from .access import RECORD_READ_ROLES, require
from .audit import event
from .dependencies import Editor, Limit, Offset, User, services
from .sessions import management_session, mutation

router = APIRouter(prefix="/object-catalog")


GRANTS_QUERY = sql.SQL("""
WITH grants AS (
    SELECT g.id, g.subject_type, g.subject_id, g.schema, g.object_name,
           g.approval_id, g.manual_source,
           ARRAY(SELECT r.rule_id FROM regex_grant_sources r WHERE r.grant_id=g.id ORDER BY r.rule_id) AS regex_rule_ids,
           g.created_at, g.revoked_at, g.updated_at, c.name AS subject_name,
           CASE WHEN g.revoked_at IS NOT NULL THEN 'revoked'
                WHEN NOT %s THEN 'object_unregistered'
                ELSE 'effective' END AS status
    FROM object_grants AS g
    JOIN feishu_subjects AS c USING (subject_type, subject_id)
    WHERE g.schema = %s AND g.object_name = %s
      AND g.subject_type = coalesce(%s, g.subject_type)
), filtered AS (
    SELECT * FROM grants WHERE %s OR status = 'effective'
)
""")


CatalogSearch = Annotated[str, Query(max_length=127, pattern=r"^[^\x00]*$")]
CatalogSchema = Annotated[str, Query(alias="schema", max_length=63, pattern=r"^[^\x00]*$")]


@router.get("", response_model=s.CatalogPage)
def objects(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    search: CatalogSearch = "",
    schema_name: CatalogSchema = "",
    kind: s.CatalogKind | None = None,
    object_name: Annotated[
        str | None, Query(min_length=1, max_length=63, pattern=r"^[^\x00]+$")
    ] = None,
):
    require(admin, *RECORD_READ_ROLES)
    return read_catalog(
        request, limit, offset, search, schema_name, kind=kind, object_name=object_name
    )


def read_catalog(
    request: Request,
    limit: int,
    offset: int,
    search: str,
    schema_name: str,
    grant_scope: tuple[s.SubjectType, str] | None = None,
    grant_status: s.CatalogGrantStatus = "all",
    *,
    kind: s.CatalogKind | None = None,
    object_name: str | None = None,
):
    source = sql.SQL("direct_grant_catalog")
    scope_params: tuple[str, ...] = ()
    if grant_scope is not None:
        source = sql.SQL("""(
            SELECT c.*, (g.id IS NOT NULL) AS granted
            FROM direct_grant_catalog c
            LEFT JOIN object_grants g ON c.registered AND g.schema = c.schema
              AND g.object_name = c.object_name AND g.revoked_at IS NULL
              AND g.subject_type = %s AND g.subject_id = %s
        ) AS scoped_catalog""")
        scope_params = grant_scope
    term, schema_filter = search.strip(), schema_name.strip()
    where: sql.Composable = sql.SQL("""
        WHERE (%s = '' OR schema = %s)
          AND (%s = '' OR strpos(lower(schema || '.' || object_name), lower(%s)) > 0)
        """)
    if grant_status == "granted":
        where += sql.SQL(" AND granted")
    elif grant_status == "ungranted":
        where += sql.SQL(" AND NOT granted")
    params = (*scope_params, schema_filter, schema_filter, term, term)
    if object_name is not None:
        where += sql.SQL(" AND object_name = %s")
        params = (*params, object_name)
    if kind is not None:
        where += sql.SQL(" AND kind = %s")
        params = (*params, kind)
    with services(request).management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        sync = found(
            conn.execute("""
            SELECT status, last_attempt_at, last_success_at, updated_at
            FROM catalog_sync_state WHERE id=1
            """).fetchone()
        )
        count = found(
            conn.execute(
                sql.SQL("SELECT count(*) AS total FROM ") + source + where, params
            ).fetchone()
        )
        rows = conn.execute(
            sql.SQL("""
                SELECT page.*, coalesce(usage.usage_count, 0) AS usage_count
                FROM (SELECT * FROM
                """)
            + source
            + where
            + sql.SQL("""
                  ORDER BY schema, object_name LIMIT %s OFFSET %s) AS page
                LEFT JOIN object_usage_counts AS usage USING (schema, object_name)
                ORDER BY page.schema, page.object_name
                """),
            (*params, limit, offset),
        ).fetchall()
    return {"items": rows, "total": count["total"], "limit": limit, "offset": offset, "sync": sync}


@router.get("/grants", response_model=s.Page[s.CatalogGrant])
def object_grants(
    request: Request,
    admin: User,
    schema_name: Annotated[
        str, Query(alias="schema", min_length=1, max_length=63, pattern=r"^[^\x00]+$")
    ],
    object_name: Annotated[str, Query(min_length=1, max_length=63, pattern=r"^[^\x00]+$")],
    subject_type: s.SubjectType | None = None,
    include_inactive: bool = False,
    limit: Limit = 25,
    offset: Offset = 0,
):
    require(admin, *RECORD_READ_ROLES)
    with services(request).management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        obj = found(
            conn.execute(
                "SELECT registered FROM object_catalog WHERE schema=%s AND object_name=%s",
                (schema_name, object_name),
            ).fetchone()
        )
        params = (
            obj["registered"],
            schema_name,
            object_name,
            subject_type,
            include_inactive,
        )
        count = found(
            conn.execute(
                GRANTS_QUERY + sql.SQL("SELECT count(*) AS total FROM filtered"), params
            ).fetchone()
        )
        rows = conn.execute(
            GRANTS_QUERY
            + sql.SQL("""
                SELECT * FROM filtered ORDER BY subject_type, created_at DESC, id DESC
                LIMIT %s OFFSET %s
                """),
            (*params, limit, offset),
        ).fetchall()
    return {"items": rows, "total": count["total"], "limit": limit, "offset": offset}


CATALOG_SETTINGS = text(
    "SELECT excluded_schemas, excluded_prefixes, updated_at FROM settings WHERE id=1"
)


@router.get("/settings", response_model=s.CatalogSettings)
def catalog_settings(request: Request, admin: User):
    require(admin, "owner")
    with management_session(request) as session:
        return found(session.execute(CATALOG_SETTINGS).mappings().one_or_none())


@router.patch("/settings", response_model=s.CatalogSettings)
def update_catalog_settings(payload: s.CatalogSettingsUpdate, request: Request, admin: Editor):
    require(admin, "owner")
    after = payload.model_dump()
    with mutation(request, admin) as session:
        result = found(session.execute(CATALOG_SETTINGS).mappings().one_or_none())
        before = {key: result[key] for key in after}
        if before != after:
            result = (
                session.execute(
                    text("""
                UPDATE settings SET excluded_schemas=:excluded_schemas,
                    excluded_prefixes=:excluded_prefixes, revision=revision+1 WHERE id=1
                RETURNING excluded_schemas, excluded_prefixes, updated_at
                """),
                    after,
                )
                .mappings()
                .one()
            )
            event(
                session,
                request,
                admin,
                "catalog.settings_updated",
                "object-catalog",
                before=before,
                after=after,
            )
    return result
