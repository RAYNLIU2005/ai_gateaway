"""Shared reporting projections. Employee scope is applied before pagination and aggregation."""

import os
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg import Connection

from ..audit import record
from ..auth import Admin, current_admin
from ..errors import ApiError
from .access import Employee, permit
from .identity import Principal, resource
from .tools import MODELS

router = APIRouter()
Viewer = Annotated[Admin, Depends(current_admin)]
Conn = Connection[dict[str, Any]]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1000000)]


def page(
    conn: Conn, request: Request, query: str, params: tuple[Any, ...], limit: int, offset: int
) -> dict[str, Any]:
    # A single statement keeps the count and page in the same snapshot, even beyond EOF.
    result = conn.execute(
        "WITH scoped AS MATERIALIZED ("
        + query
        + """)
       SELECT (SELECT count(*) FROM scoped) AS total,
       coalesce((SELECT jsonb_agg(to_jsonb(t)) FROM (SELECT * FROM scoped LIMIT %s OFFSET %s) t),'[]') AS items""",
        (*params, limit, offset),
    ).fetchone()
    assert result
    return {**result, "limit": limit, "offset": offset, "request_id": request.state.request_id}


def resource_info(conn: Conn) -> dict[str, Any]:
    row = conn.execute("SELECT enabled,tools,version,updated_at FROM mcp_policy").fetchone()
    assert row
    return {
        **row,
        "address": resource() if os.getenv("GATEWAY_ENTERPRISE_ORIGIN") else None,
        "configured": bool(os.getenv("GATEWAY_ENTERPRISE_ISSUER")),
        "available_tools": list(MODELS),
    }


@router.get("/api/admin/mcp-service")
def service(request: Request, admin: Viewer) -> dict[str, Any]:
    with request.app.state.services.management.connection() as conn:
        return resource_info(conn)


@router.get("/api/me")
def me(request: Request, who: Employee) -> dict[str, Any]:
    return {
        "id": who.employee,
        "name": who.name,
        "account": who.account,
        "department": who.department,
        "csrf_token": request.state.enterprise_csrf,
    }


def catalog(conn: Conn, source: str, employee: str | None) -> list[dict[str, Any]]:
    return list(
        conn.execute(
            """SELECT v.schema,v.object_name,v.generation,v.discoverable,o.kind,
       EXISTS(SELECT 1 FROM enterprise_access a WHERE a.generation=v.generation AND a.employee=%s) AS readable
       FROM enterprise_visibility v JOIN approved_objects o USING(schema,object_name)
       WHERE v.source=%s AND lower(left(v.schema,3))<>'pg_' AND lower(v.schema)<>'information_schema'
       AND (%s::uuid IS NULL OR v.discoverable OR EXISTS (SELECT 1 FROM enterprise_access g WHERE g.generation=v.generation AND g.employee=%s))
       ORDER BY v.schema,v.object_name""",
            (employee, source, employee, employee),
        ).fetchall()
    )


def workspace(request: Request, who: Principal | None) -> dict[str, Any]:
    sv = request.app.state.services
    uid = who.employee if who else None
    with sv.management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        if uid:
            members = conn.execute(
                """SELECT id,display_name,account,department,enabled,directory_active,version,oa_identity IS NOT NULL AS mapped
             FROM enterprise_users WHERE id=%s AND enabled AND directory_active""",
                (uid,),
            ).fetchall()
            if not members:
                raise ApiError(403, "account_disabled", "Account unavailable")
        else:
            members = conn.execute("""SELECT id,display_name,account,department,enabled,directory_active,version,oa_identity IS NOT NULL AS mapped
             FROM enterprise_users ORDER BY display_name,id""").fetchall()
        data: dict[str, Any] = {
            "users": members,
            "service": resource_info(conn),
            "source": sv.settings.source_id,
            "objects": catalog(conn, sv.settings.source_id, uid),
            "grants": conn.execute(
                """SELECT id,employee,schema,object_name,generation,application,version,valid_from,valid_until FROM enterprise_access
             WHERE source=%s AND (%s::uuid IS NULL OR employee=%s) ORDER BY valid_from,id""",
                (sv.settings.source_id, uid, uid),
            ).fetchall(),
            "applications": conn.execute(
                """SELECT id,employee,schema,object_name,reason,state,oa_id,created_at,decided_at,effective_at,error_code
             FROM enterprise_applications WHERE source=%s AND (%s::uuid IS NULL OR employee=%s) ORDER BY created_at DESC,id""",
                (sv.settings.source_id, uid, uid),
            ).fetchall(),
            "clients": [
                value for value in os.getenv("GATEWAY_ENTERPRISE_CLIENTS", "").split(",") if value
            ],
            "generated_at": conn.execute("SELECT now() AS ts").fetchone()["ts"],
        }
        if who:
            data["devices"] = conn.execute(
                """SELECT id,client,issued_at,last_seen,expires_at,revoked_at,compensated_at
            FROM enterprise_instances WHERE employee=%s AND NOT web ORDER BY issued_at DESC,id""",
                (uid,),
            ).fetchall()
        else:
            data["catalog"] = conn.execute(
                """SELECT a.schema,a.object_name,a.kind,coalesce(v.discoverable,false) discoverable
             FROM approved_objects a LEFT JOIN enterprise_visibility v ON v.source=%s AND a.schema=v.schema AND a.object_name=v.object_name
             WHERE lower(left(a.schema,3))<>'pg_' AND lower(a.schema)<>'information_schema' ORDER BY a.schema,a.object_name""",
                (sv.settings.source_id,),
            ).fetchall()
        return data


@router.get("/api/me/summary")
@router.get("/api/me/connection")
@router.get("/api/me/workspace")
def my_workspace(request: Request, who: Employee) -> dict[str, Any]:
    return workspace(request, who)


@router.get("/api/admin/enterprise/overview")
def overview(request: Request, admin: Viewer) -> dict[str, Any]:
    return workspace(request, None)


@router.get("/api/me/catalog")
@router.get("/api/me/grants")
def my_catalog(
    request: Request, who: Employee, limit: Limit = 25, offset: Offset = 0
) -> dict[str, Any]:
    sv = request.app.state.services
    with sv.management.connection() as conn:
        records = catalog(conn, sv.settings.source_id, who.employee)
        if request.url.path.endswith("/grants"):
            records = [r for r in records if r["readable"]]
        return {
            "items": records[offset : offset + limit],
            "total": len(records),
            "offset": offset,
            "limit": limit,
            "request_id": request.state.request_id,
        }


@router.get("/api/me/authorizations")
def devices(
    request: Request, who: Employee, limit: Limit = 25, offset: Offset = 0
) -> dict[str, Any]:
    with request.app.state.services.management.connection() as conn:
        return page(
            conn,
            request,
            """SELECT id,client,issued_at,last_seen,expires_at,revoked_at,compensated_at FROM enterprise_instances
          WHERE employee=%s AND NOT web ORDER BY issued_at DESC,id""",
            (who.employee,),
            limit,
            offset,
        )


@router.get("/api/admin/enterprise-users")
def users(
    request: Request, admin: Viewer, q: str = "", limit: Limit = 25, offset: Offset = 0
) -> dict[str, Any]:
    with request.app.state.services.management.connection() as conn:
        return page(
            conn,
            request,
            """SELECT id,account,display_name,department,enabled,directory_active,version
          FROM enterprise_users WHERE strpos(lower(concat_ws(' ',account,display_name,department)),lower(%s))>0 ORDER BY verified_at DESC,id""",
            (q,),
            limit,
            offset,
        )


@router.get("/api/admin/enterprise-users/{user_id}")
def profile(user_id: UUID, request: Request, admin: Viewer) -> dict[str, Any]:
    with request.app.state.services.management.connection() as conn:
        row = conn.execute(
            "SELECT id,account,display_name,department,enabled,directory_active,version FROM enterprise_users WHERE id=%s",
            (user_id,),
        ).fetchone()
        if not row:
            raise ApiError(404, "unknown_user", "User unavailable")
        return dict(row)


@router.get("/api/admin/enterprise-users/{user_id}/grants")
def grants(
    user_id: UUID, request: Request, admin: Viewer, limit: Limit = 25, offset: Offset = 0
) -> dict[str, Any]:
    with request.app.state.services.management.connection() as conn:
        return page(
            conn,
            request,
            """SELECT g.*,v.id IS NOT NULL AS effective FROM enterprise_grants g LEFT JOIN enterprise_access v ON g.id=v.id
        WHERE g.employee=%s AND g.source=%s ORDER BY g.valid_from DESC,g.id""",
            (user_id, request.app.state.services.settings.source_id),
            limit,
            offset,
        )


def application_page(
    request: Request, uid: str | None, key: UUID | None, limit: int, offset: int
) -> dict[str, Any]:
    with request.app.state.services.management.connection() as conn:
        data = page(
            conn,
            request,
            """SELECT id,employee,schema,object_name,reason,state,oa_id,created_at,decided_at,effective_at,error_code
            FROM enterprise_applications WHERE (%s::uuid IS NULL OR employee=%s) AND (%s::uuid IS NULL OR id=%s)
            AND source=%s ORDER BY created_at DESC,id""",
            (uid, uid, key, key, request.app.state.services.settings.source_id),
            limit,
            offset,
        )
        return single(data) if key else data


def single(data: dict[str, Any]) -> dict[str, Any]:
    if not data["items"]:
        raise ApiError(404, "record_unavailable", "Record unavailable")
    return dict(data["items"][0])


@router.get("/api/me/applications")
def applications(
    request: Request, who: Employee, limit: Limit = 25, offset: Offset = 0
) -> dict[str, Any]:
    return application_page(request, who.employee, None, limit, offset)


@router.get("/api/me/applications/{entry}")
def application(entry: UUID, request: Request, who: Employee) -> dict[str, Any]:
    return application_page(request, who.employee, entry, 1, 0)


@router.get("/api/admin/enterprise-approvals")
def approvals(
    request: Request, admin: Viewer, limit: Limit = 25, offset: Offset = 0
) -> dict[str, Any]:
    return application_page(request, None, None, limit, offset)


@router.get("/api/admin/enterprise-approvals/{entry}")
def approval(entry: UUID, request: Request, admin: Viewer) -> dict[str, Any]:
    return application_page(request, None, entry, 1, 0)


def calls(
    request: Request,
    uid: str | None,
    limit: int,
    offset: int,
    days: int = 7,
    *,
    key: UUID | None = None,
    queries: bool = False,
    status: str | None = None,
    tool: str | None = None,
    client: str | None = None,
    search: str = "",
) -> dict[str, Any]:
    # The workspace projection excludes authorization evidence, peer identities and SQL originals.
    with request.app.state.services.management.connection() as conn:
        return page(
            conn,
            request,
            """SELECT c.id,c.employee,c.client,c.tool,c.created_at,c.status,c.elapsed_ms,c.error_code,
         CASE WHEN %s THEN NULL ELSE c.actor_name END actor_name,CASE WHEN %s THEN NULL ELSE c.department END department,
         CASE WHEN %s THEN NULL ELSE c.authorization_id END instance, c.trace_id, q.id AS query_id,q.objects,q.row_count,q.truncated
         FROM mcp_calls c LEFT JOIN enterprise_queries q ON q.call_id=c.id
         WHERE (%s::uuid IS NULL OR c.employee=%s) AND (%s::uuid IS NULL OR c.id=%s OR q.id=%s)
         AND (NOT %s OR q.id IS NOT NULL)
         AND (%s::uuid IS NOT NULL OR c.created_at >= (date_trunc('day',now() AT TIME ZONE 'Asia/Shanghai')-(%s-1)*interval '1 day') AT TIME ZONE 'Asia/Shanghai')
         AND (%s::text IS NULL OR c.status=%s) AND (%s::text IS NULL OR c.tool=%s) AND (%s::text IS NULL OR c.client=%s)
         AND strpos(lower(concat_ws(' ',c.id,c.actor_name,c.client,q.objects,q.id)),lower(%s))>0
         ORDER BY c.created_at DESC,c.id,q.id""",
            (
                bool(uid),
                bool(uid),
                bool(uid),
                uid,
                uid,
                key,
                key,
                key,
                queries,
                key,
                days,
                status,
                status,
                tool,
                tool,
                client,
                client,
                search,
            ),
            limit,
            offset,
        )


@router.get("/api/admin/mcp-calls")
def activity(
    request: Request,
    admin: Viewer,
    employee_id: UUID | None = None,
    limit: Limit = 25,
    offset: Offset = 0,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    status: str | None = None,
    tool: str | None = None,
    client: str | None = None,
    search: str = "",
) -> dict[str, Any]:
    return calls(
        request,
        str(employee_id) if employee_id else None,
        limit,
        offset,
        days,
        status=status,
        tool=tool,
        client=client,
        search=search,
    )


@router.get("/api/admin/mcp-calls/{entry}")
def activity_detail(entry: UUID, request: Request, admin: Viewer) -> dict[str, Any]:
    data = calls(request, None, 100, 0, key=entry)
    return {
        **single(data),
        "queries": [r["query_id"] for r in data["items"] if r["query_id"]],
        "complete": data["total"] <= 100,
    }


@router.get("/api/me/sql-requests")
def my_queries(
    request: Request,
    who: Employee,
    limit: Limit = 25,
    offset: Offset = 0,
    status: str | None = None,
    search: str = "",
) -> dict[str, Any]:
    return calls(
        request, who.employee, limit, offset, 90, queries=True, status=status, search=search
    )


@router.get("/api/me/sql-requests/{entry}")
def my_detail(entry: UUID, request: Request, who: Employee) -> dict[str, Any]:
    return single(calls(request, who.employee, 1, 0, key=entry, queries=True))


@router.get("/api/admin/enterprise-queries/{entry}/original")
def original(entry: UUID, request: Request, admin: Viewer) -> dict[str, str]:
    permit(admin)
    sv = request.app.state.services
    with sv.management.connection() as conn:
        row = conn.execute(
            "SELECT ciphertext FROM enterprise_originals WHERE id=%s AND expires_at>now()", (entry,)
        ).fetchone()
        record(
            conn,
            request_id=request.state.request_id,
            actor="administrator:" + admin.id,
            action="enterprise.original.read" if row else "enterprise.original.expired",
            resource=entry.hex,
        )
    if not row:
        raise ApiError(404, "original_unavailable", "Original unavailable")
    text = sv.settings.sql_original_cipher.decrypt(bytes(row["ciphertext"])).decode()
    if not text.startswith(entry.hex):
        raise ApiError(503, "original_mismatch", "Original unavailable")
    return {"sql": text[len(entry.hex) :]}


@router.get("/api/admin/enterprise/requests")
def channels(
    request: Request,
    admin: Viewer,
    channel: Literal["all", "feishu", "mcp"] = "all",
    days: Annotated[int, Query(ge=1, le=30)] = 7,
    limit: Limit = 25,
    offset: Offset = 0,
) -> dict[str, Any]:
    with request.app.state.services.management.connection() as conn:
        return page(
            conn,
            request,
            """SELECT * FROM (
          SELECT request_id AS id,CASE WHEN app_id IS NOT NULL AND tenant_key IS NOT NULL THEN 'feishu' ELSE 'unknown' END channel,agent_name AS client,
          coalesce(chat_id,sender_open_id) actor,created_at,status,elapsed_ms,error_code,row_count FROM sql_requests
          UNION ALL SELECT q.id::text,'mcp',c.client,c.actor_name,q.created_at,q.status,q.elapsed_ms,q.error_code,q.row_count
          FROM enterprise_queries q JOIN mcp_calls c ON c.id=q.call_id) data
          WHERE (%s='all' OR channel=%s) AND created_at >= (date_trunc('day',now() AT TIME ZONE 'Asia/Shanghai')-(%s-1)*interval '1 day') AT TIME ZONE 'Asia/Shanghai'
          ORDER BY created_at DESC,id,channel""",
            (channel, channel, days),
            limit,
            offset,
        )
