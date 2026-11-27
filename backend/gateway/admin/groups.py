from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Request
from psycopg.errors import UniqueViolation

from .. import schemas as s
from ..errors import ApiError
from .common import (
    ID,
    Editor,
    Limit,
    Offset,
    User,
    event,
    fetch_one,
    list_page,
    mutation,
    require,
)

router = APIRouter()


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
