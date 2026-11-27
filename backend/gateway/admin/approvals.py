from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Request
from psycopg.types.json import Jsonb

from .. import schemas as s
from ..errors import ApiError
from .common import (
    ID,
    RECORD_READ_ROLES,
    Conn,
    Editor,
    Limit,
    Offset,
    User,
    event,
    fetch_one,
    list_page,
    mutation,
    require,
    services,
)

router = APIRouter()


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
