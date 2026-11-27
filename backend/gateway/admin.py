from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from psycopg import Connection, sql
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from . import schemas as s
from .audit import record
from .auth import Admin, current_admin, mutating_admin
from .db import Services
from .errors import ApiError

router = APIRouter(prefix="/api/admin", tags=["administration"])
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


@router.get("/administrators", response_model=s.Page[s.Administrator])
def administrators(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    return list_page(request, "administrators", limit, offset)


@router.get("/administrators/{entry_id}", response_model=s.Administrator)
def get_administrator(request: Request, _admin: User, entry_id: ID):
    with services(request).management.connection() as conn:
        return fetch_one(conn, "SELECT * FROM administrators WHERE id = %s", (entry_id,))


@router.post("/administrators", status_code=201, response_model=s.Administrator)
def add_administrator(payload: s.AdministratorCreate, request: Request, admin: Editor):
    require(admin, "owner")
    sv = services(request)
    identity = sv.directory.find_user(payload.username)
    if identity is None:
        raise ApiError(404, "directory_user_not_found", "Directory user was not found")
    try:
        with mutation(request, admin) as conn:
            row = fetch_one(
                conn,
                """
                INSERT INTO administrators (id, directory_id, entry_uuid, username, role)
                VALUES (%s, %s, %s, %s, %s) RETURNING *
                """,
                (
                    uuid4().hex,
                    sv.settings.ldap_directory_id,
                    identity.entry_uuid,
                    identity.username,
                    payload.role,
                ),
            )
            event(conn, request, admin, "administrator.created", row["id"], role=payload.role)
    except UniqueViolation:
        raise ApiError(
            409, "administrator_exists", "The administrator is already registered"
        ) from None
    return row


@router.patch("/administrators/{entry_id}", response_model=s.Administrator)
def patch_administrator(
    entry_id: ID, payload: s.AdministratorPatch, request: Request, admin: Editor
):
    require(admin, "owner")
    if payload.role is None and payload.enabled is None:
        raise ApiError(422, "invalid_request", "Provide a role or enabled status")
    with mutation(request, admin) as conn:
        original = fetch_one(
            conn, "SELECT * FROM administrators WHERE id = %s FOR UPDATE", (entry_id,)
        )
        role = payload.role if payload.role is not None else original["role"]
        enabled = payload.enabled if payload.enabled is not None else original["enabled"]
        if original["role"] == "owner" and original["enabled"] and (role != "owner" or not enabled):
            other_owner = conn.execute(
                "SELECT 1 FROM administrators WHERE role='owner' AND enabled AND id <> %s",
                (entry_id,),
            ).fetchone()
            if other_owner is None:
                raise ApiError(409, "last_owner", "Cannot remove the last active owner")
        row = fetch_one(
            conn,
            "UPDATE administrators SET role=%s, enabled=%s WHERE id=%s RETURNING *",
            (role, enabled, entry_id),
        )
        if (role, enabled) != (original["role"], original["enabled"]):
            conn.execute("DELETE FROM admin_sessions WHERE administrator_id = %s", (entry_id,))
        event(
            conn,
            request,
            admin,
            "administrator.updated",
            entry_id,
            before={"role": original["role"], "enabled": original["enabled"]},
            after={"role": role, "enabled": enabled},
        )
    return row


@router.get("/execution-tokens", response_model=s.Page[s.Token])
def list_tokens(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    return list_page(request, "execution_tokens", limit, offset)


@router.post("/execution-tokens", status_code=201, response_model=s.IssuedToken)
def issue_token(payload: s.TokenCreate, request: Request, admin: Editor):
    require(admin, "owner")
    secret = "qgw_" + secrets.token_urlsafe(32)
    with mutation(request, admin) as conn:
        row = fetch_one(
            conn,
            """
            INSERT INTO execution_tokens (id, token_hash, name, app_id, tenant_key,
                                          created_by, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id, name, app_id, tenant_key, expires_at, revoked_at, created_at
            """,
            (
                uuid4().hex,
                hashlib.sha256(secret.encode()).hexdigest(),
                payload.name,
                payload.app_id,
                payload.tenant_key,
                admin.id,
                datetime.now(UTC) + timedelta(days=payload.expires_in_days),
            ),
        )
        event(conn, request, admin, "token.issued", row["id"], app_id=payload.app_id)
    return {**row, "token": secret}


@router.delete("/execution-tokens/{entry_id}", status_code=204)
def revoke_token(entry_id: ID, request: Request, admin: Editor) -> Response:
    require(admin, "owner")
    with mutation(request, admin) as conn:
        row = fetch_one(conn, "SELECT revoked_at FROM execution_tokens WHERE id=%s", (entry_id,))
        if row["revoked_at"] is None:
            conn.execute("UPDATE execution_tokens SET revoked_at=now() WHERE id=%s", (entry_id,))
            event(conn, request, admin, "token.revoked", entry_id)
    return Response(status_code=204)


@router.get("/groups", response_model=s.Page[s.Group])
def groups(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    return list_page(request, "chat_groups", limit, offset)


@router.post("/groups", status_code=201, response_model=s.Group)
def add_group(payload: s.GroupCreate, request: Request, admin: Editor):
    require(admin, "owner", "operator")
    try:
        with mutation(request, admin) as conn:
            row = fetch_one(
                conn,
                "INSERT INTO chat_groups VALUES (%s, %s, %s, %s, %s, %s) RETURNING *",
                (
                    uuid4().hex,
                    payload.app_id,
                    payload.tenant_key,
                    payload.chat_id,
                    payload.name,
                    payload.enabled,
                ),
            )
            event(conn, request, admin, "group.created", row["id"], enabled=payload.enabled)
    except UniqueViolation:
        raise ApiError(409, "group_exists", "The group is already registered") from None
    return row


@router.patch("/groups/{entry_id}", response_model=s.Group)
def patch_group(entry_id: ID, payload: s.GroupPatch, request: Request, admin: Editor):
    require(admin, "owner", "operator")
    if payload.name is None and payload.enabled is None:
        raise ApiError(422, "invalid_request", "Provide a name or enabled status")
    with mutation(request, admin) as conn:
        original = fetch_one(conn, "SELECT * FROM chat_groups WHERE id=%s", (entry_id,))
        row = fetch_one(
            conn,
            "UPDATE chat_groups SET name=COALESCE(%s,name), enabled=COALESCE(%s,enabled) "
            "WHERE id=%s RETURNING *",
            (payload.name, payload.enabled, entry_id),
        )
        event(
            conn,
            request,
            admin,
            "group.updated",
            entry_id,
            before={"name": original["name"], "enabled": original["enabled"]},
            after={"name": row["name"], "enabled": row["enabled"]},
        )
    return row


@router.get("/objects", response_model=s.Page[s.ApprovedObject])
def objects(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    return list_page(request, "approved_objects", limit, offset)


@router.get("/permissions", response_model=s.Page[s.Grant])
def grants(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    return list_page(request, "object_grants", limit, offset)


@router.get("/permission-changes", response_model=s.Page[s.AuditSummary])
def permission_changes(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    return list_page(request, "audit_events", limit, offset, permission_changes=True)


@router.get("/permission-changes/{event_id}", response_model=s.AuditEvent)
def get_permission_change(event_id: EventID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with services(request).management.connection() as conn:
        return fetch_one(
            conn, f"SELECT * FROM audit_events WHERE id=%s AND {PERMISSION_ACTIONS}", (event_id,)
        )


@router.delete("/object-grants/{entry_id}", status_code=204)
def revoke_grant(entry_id: ID, request: Request, admin: Editor) -> Response:
    require(admin, "owner", "operator")
    with mutation(request, admin) as conn:
        row = fetch_one(conn, "SELECT * FROM object_grants WHERE id=%s", (entry_id,))
        if row["revoked_at"] is None:
            conn.execute("UPDATE object_grants SET revoked_at=now() WHERE id=%s", (entry_id,))
            event(conn, request, admin, "grant.revoked", entry_id, approval_id=row["approval_id"])
    return Response(status_code=204)


@router.get("/approvals", response_model=s.Page[s.ApprovalSummary])
def approvals(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    return list_page(request, "approvals", limit, offset)


@router.get("/approvals/{entry_id}", response_model=s.Approval)
def get_approval(entry_id: ID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with services(request).management.connection() as conn:
        return fetch_one(conn, "SELECT * FROM approvals WHERE id=%s", (entry_id,))


def ensure_objects(conn: Conn, refs: list[s.ObjectRef]) -> None:
    pairs = {(ref.schema_name, ref.object_name) for ref in refs}
    if len(pairs) != len(refs):
        raise ApiError(422, "duplicate_object", "Object names must be unique in an application")
    for pair in pairs:
        if not conn.execute(
            "SELECT 1 FROM approved_objects WHERE schema=%s AND object_name=%s", pair
        ).fetchone():
            raise ApiError(422, "unregistered_object", "An object is not in the reviewed registry")


@router.post("/approvals", status_code=201, response_model=s.Approval)
def request_approval(payload: s.ApprovalCreate, request: Request, admin: Editor):
    require(admin, "owner", "operator")
    with mutation(request, admin) as conn:
        ensure_objects(conn, payload.objects)
        if payload.subject_type == "group":
            fetch_one(
                conn,
                "SELECT id FROM chat_groups WHERE app_id=%s AND tenant_key=%s AND chat_id=%s",
                (payload.app_id, payload.tenant_key, payload.subject_id),
            )
        row = fetch_one(
            conn,
            """
            INSERT INTO approvals (id, subject_type, app_id, tenant_key, subject_id,
                                   objects, reason, requested_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *
            """,
            (
                uuid4().hex,
                payload.subject_type,
                payload.app_id,
                payload.tenant_key,
                payload.subject_id,
                Jsonb([ref.model_dump(by_alias=True) for ref in payload.objects]),
                payload.reason,
                admin.id,
            ),
        )
        event(
            conn, request, admin, "approval.requested", row["id"], subject_type=payload.subject_type
        )
    return row


@router.post("/approvals/{entry_id}/decisions", status_code=201, response_model=s.Approval)
def decide_approval(entry_id: ID, payload: s.DecisionCreate, request: Request, admin: Editor):
    require(admin, "owner", "approver")
    with mutation(request, admin) as conn:
        original = fetch_one(conn, "SELECT * FROM approvals WHERE id=%s FOR UPDATE", (entry_id,))
        if original["requested_by"] == admin.id:
            raise ApiError(
                403, "self_approval_forbidden", "The requester cannot decide this application"
            )
        if original["status"] != "pending":
            raise ApiError(409, "already_decided", "The application has already been decided")
        grant_ids: list[str] = []
        if payload.decision == "approved":
            refs = [s.ObjectRef.model_validate(ref) for ref in original["objects"]]
            ensure_objects(conn, refs)
            for ref in refs:
                grant_id = uuid4().hex
                active = conn.execute(
                    """
                    INSERT INTO object_grants (id, subject_type, app_id, tenant_key, subject_id,
                                               schema, object_name, approval_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (subject_type, app_id, tenant_key, subject_id, schema, object_name)
                      WHERE revoked_at IS NULL DO NOTHING RETURNING id
                    """,
                    (
                        grant_id,
                        original["subject_type"],
                        original["app_id"],
                        original["tenant_key"],
                        original["subject_id"],
                        ref.schema_name,
                        ref.object_name,
                        entry_id,
                    ),
                ).fetchone()
                if active:
                    grant_ids.append(grant_id)
        row = fetch_one(
            conn,
            "UPDATE approvals SET status=%s, decided_by=%s, decision_reason=%s, decided_at=now() "
            "WHERE id=%s RETURNING *",
            (payload.decision, admin.id, payload.reason, entry_id),
        )
        event(conn, request, admin, f"approval.{payload.decision}", entry_id, grant_ids=grant_ids)
    return row


@router.get("/sql-requests", response_model=s.Page[s.SqlSummary])
def sql_requests(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    request_id: RequestFilter = None,
):
    require(admin, *RECORD_READ_ROLES)
    return list_page(request, "sql_requests", limit, offset, request_id)


@router.get("/sql-requests/{entry_id}", response_model=s.SqlRecord)
def get_sql_request(entry_id: ID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with services(request).management.connection() as conn:
        return fetch_one(conn, "SELECT * FROM sql_requests WHERE request_id=%s", (entry_id,))


@router.get("/audit-events", response_model=s.Page[s.AuditSummary])
def audit_events(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    request_id: RequestFilter = None,
):
    require(admin, *RECORD_READ_ROLES)
    return list_page(request, "audit_events", limit, offset, request_id)


@router.get("/audit-events/{event_id}", response_model=s.AuditEvent)
def get_audit_event(event_id: EventID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with services(request).management.connection() as conn:
        return fetch_one(conn, "SELECT * FROM audit_events WHERE id=%s", (event_id,))
