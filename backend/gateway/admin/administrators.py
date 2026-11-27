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
    services,
)

router = APIRouter()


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
