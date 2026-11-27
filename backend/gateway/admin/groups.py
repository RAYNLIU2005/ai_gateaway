from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Request
from psycopg.errors import UniqueViolation
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .. import schemas as s
from ..errors import ApiError
from .common import ID, Editor, Limit, Offset, User, event, found, list_page, mutation, require
from .models import ChatGroup

router = APIRouter()


@router.get("/groups", response_model=s.Page[s.Group])
def groups(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    query = select(ChatGroup.__table__).order_by(ChatGroup.name, ChatGroup.id)
    return list_page(request, query, limit, offset)


@router.post("/groups", status_code=201, response_model=s.Group)
def add_group(payload: s.GroupCreate, request: Request, admin: Editor):
    require(admin, "owner", "operator")
    row = ChatGroup(id=uuid4().hex, **payload.model_dump())
    try:
        with mutation(request, admin) as session:
            session.add(row)
            event(session, request, admin, "group.created", row.id, enabled=payload.enabled)
    except IntegrityError as exc:
        if not isinstance(exc.orig, UniqueViolation):
            raise
        raise ApiError(409, "group_exists", "The group is already registered") from None
    return row


@router.patch("/groups/{entry_id}", response_model=s.Group)
def patch_group(entry_id: ID, payload: s.GroupPatch, request: Request, admin: Editor):
    require(admin, "owner", "operator")
    if payload.name is None and payload.enabled is None:
        raise ApiError(422, "invalid_request", "Provide a name or enabled status")
    with mutation(request, admin) as session:
        row = found(session.get(ChatGroup, entry_id))
        before = {"name": row.name, "enabled": row.enabled}
        if payload.name is not None:
            row.name = payload.name
        if payload.enabled is not None:
            row.enabled = payload.enabled
        event(
            session,
            request,
            admin,
            "group.updated",
            entry_id,
            before=before,
            after={"name": row.name, "enabled": row.enabled},
        )
    return row
