from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Request
from psycopg.errors import UniqueViolation
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from gateway.modules.identity.infrastructure.orm import Administrator, AdminSession

from .. import schemas as s
from ..errors import ApiError, found
from .common import (
    ID,
    Editor,
    Limit,
    Offset,
    RecordFilter,
    User,
    event,
    list_page,
    management_session,
    mutation,
    require,
    services,
)

router = APIRouter()


@router.get("/administrators", response_model=s.Page[s.Administrator])
def administrators(
    request: Request,
    _admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    record_id: RecordFilter = None,
):
    query = select(
        Administrator.id,
        Administrator.username,
        Administrator.role,
        Administrator.enabled,
        Administrator.created_at,
        Administrator.last_login_at,
        Administrator.updated_at,
    ).order_by(Administrator.created_at.desc(), Administrator.id.desc())
    if record_id is not None:
        query = query.where(Administrator.id == record_id)
    return list_page(request, query, limit, offset)


@router.get("/administrators/{entry_id}", response_model=s.Administrator)
def get_administrator(request: Request, _admin: User, entry_id: ID):
    with management_session(request) as session:
        return found(session.get(Administrator, entry_id))


@router.post("/administrators", status_code=201, response_model=s.Administrator)
def add_administrator(payload: s.AdministratorCreate, request: Request, admin: Editor):
    require(admin, "owner")
    sv = services(request)
    identity = sv.directory.find_user(payload.username)
    if identity is None:
        raise ApiError(404, "directory_user_not_found", "Directory user was not found")
    row = Administrator(
        id=uuid4().hex,
        directory_id=sv.settings.ldap_directory_id,
        entry_uuid=identity.entry_uuid,
        username=identity.username,
        role=payload.role,
    )
    try:
        with mutation(request, admin) as session:
            session.add(row)
            event(session, request, admin, "administrator.created", row.id, role=payload.role)
    except IntegrityError as exc:
        if not isinstance(exc.orig, UniqueViolation):
            raise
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
    with mutation(request, admin) as session:
        row = found(session.get(Administrator, entry_id, with_for_update=True))
        previous_role, previous_enabled = row.role, row.enabled
        role = payload.role if payload.role is not None else previous_role
        enabled = payload.enabled if payload.enabled is not None else previous_enabled
        if previous_role == "owner" and previous_enabled and (role != "owner" or not enabled):
            other_owner = session.scalar(
                select(Administrator.id)
                .where(
                    Administrator.role == "owner",
                    Administrator.enabled,
                    Administrator.id != entry_id,
                )
                .limit(1)
            )
            if other_owner is None:
                raise ApiError(409, "last_owner", "Cannot remove the last active owner")
        row.role, row.enabled = role, enabled
        if (role, enabled) != (previous_role, previous_enabled):
            session.execute(delete(AdminSession).where(AdminSession.administrator_id == entry_id))
        event(
            session,
            request,
            admin,
            "administrator.updated",
            entry_id,
            before={"role": previous_role, "enabled": previous_enabled},
            after={"role": role, "enabled": enabled},
        )
    return row
