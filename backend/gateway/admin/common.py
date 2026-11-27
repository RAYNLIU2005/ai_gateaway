from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Annotated, Any, cast

from fastapi import Depends, Path, Query, Request
from psycopg import Connection, sql

from ..audit import record
from ..auth import Admin, current_admin, mutating_admin
from ..db import Services
from ..errors import ApiError

User = Annotated[Admin, Depends(current_admin)]
Editor = Annotated[Admin, Depends(mutating_admin)]
ID = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
EventID = Annotated[int, Path(gt=0, le=2**63 - 1)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100000)]
RequestFilter = Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")]
Conn = Connection[dict[str, Any]]
RECORD_READ_ROLES = ("owner", "operator", "approver", "auditor")
PERMISSION_ACTIONS = "action IN ('approval.approved', 'grant.revoked')"


def services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


def require(admin: Admin, *roles: str) -> None:
    if admin.role not in roles:
        raise ApiError(403, "admin_permission_denied", "Insufficient administration permissions")


@contextmanager
def mutation(request: Request, admin: Admin) -> Iterator[Conn]:
    with services(request).management.connection() as conn:
        # Serialize operator actions with administrator changes. A role obtained
        # during request admission is rechecked before a privileged mutation.
        conn.execute("SELECT pg_advisory_xact_lock(740617092)")
        actor = conn.execute(
            "SELECT role FROM administrators WHERE id = %s AND enabled", (admin.id,)
        ).fetchone()
        if not actor or actor["role"] != admin.role:
            raise ApiError(403, "admin_permission_denied", "Administrator permissions changed")
        yield conn


def event(
    conn: Conn, request: Request, admin: Admin, action: str, resource: str, **details: Any
) -> None:
    record(
        conn,
        request_id=request.state.request_id,
        actor=f"administrator:{admin.id}",
        action=action,
        resource=resource,
        details=details,
    )


def fetch_one(conn: Conn, statement: str, values: Sequence[Any]) -> dict[str, Any]:
    row = conn.execute(statement, values).fetchone()
    if row is None:
        raise ApiError(404, "not_found", "Record not found")
    return row


# These identifiers and SQL fragments are fixed by the routes, never submitted by a caller.
LISTS = {
    "administrators": (
        "id, username, role, enabled, created_at, last_login_at",
        "created_at DESC, id DESC",
    ),
    "execution_tokens": (
        "id, name, app_id, tenant_key, expires_at, revoked_at, created_at",
        "created_at DESC, id DESC",
    ),
    "chat_groups": ("id, app_id, tenant_key, chat_id, name, enabled", "name, id"),
    "approved_objects": ("schema, object_name, kind", "schema, object_name"),
    "object_grants": ("*", "created_at DESC, id DESC"),
    "approvals": (
        "id, subject_type, app_id, tenant_key, subject_id, status, requested_by, created_at, decided_at",
        "created_at DESC, id DESC",
    ),
    "sql_requests": (
        "request_id, agent_name, chat_type, status, error_code, row_count, elapsed_ms, created_at",
        "created_at DESC, request_id DESC",
    ),
    "audit_events": (
        "id, request_id, actor, action, resource, created_at",
        "created_at DESC, id DESC",
    ),
}


def list_page(
    request: Request,
    table: str,
    limit: int,
    offset: int,
    request_id: str | None = None,
    *,
    permission_changes: bool = False,
) -> dict[str, Any]:
    fields, ordering = LISTS[table]
    condition: sql.SQL = sql.SQL("")
    params: list[Any] = []
    if request_id is not None:
        condition = sql.SQL(" WHERE request_id = %s")
        params.append(request_id)
    if permission_changes:
        condition = sql.SQL(f" WHERE {PERMISSION_ACTIONS}")
    with services(request).management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        total = conn.execute(
            sql.SQL("SELECT count(*) AS total FROM {}{}").format(sql.Identifier(table), condition),
            params,
        ).fetchone()
        rows = conn.execute(
            sql.SQL("SELECT {} FROM {}{} ORDER BY {} LIMIT %s OFFSET %s").format(
                sql.SQL(fields), sql.Identifier(table), condition, sql.SQL(ordering)
            ),
            [*params, limit, offset],
        ).fetchall()
    return {
        "items": rows,
        "total": total["total"] if total else 0,
        "limit": limit,
        "offset": offset,
    }
