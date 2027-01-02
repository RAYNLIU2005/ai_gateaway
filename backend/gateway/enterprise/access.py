"""Atomic access mutations for independent enterprise principals."""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from psycopg.errors import UniqueViolation
from pydantic import Field

from ..audit import record
from ..auth import Admin, mutating_admin
from ..errors import ApiError
from ..schemas import Input
from .approvals import submit
from .identity import COOKIE, Principal, employee
from .tools import MODELS, Identifier

router = APIRouter()
Actor = Annotated[Admin, Depends(mutating_admin)]
Employee = Annotated[Principal, Depends(employee)]
Version = Annotated[int, Field(ge=1)]
Reason = Annotated[str, Field(min_length=1, max_length=300, pattern=r"[^\s]")]


class Versioned(Input):
    version: Version


class EmployeeStatus(Versioned):
    enabled: bool


class ObjectRef(Input):
    schema_name: Identifier = Field(alias="schema")
    table: Identifier


class Direct(ObjectRef, Versioned):
    reason: Reason


class Visibility(ObjectRef):
    discoverable: bool


class Application(ObjectRef):
    reason: Reason
    submission_key: UUID


class Policy(Versioned):
    enabled: bool
    tools: list[Literal["list_authorized_objects", "describe_table", "read_rows", "query_sql"]] = (
        Field(max_length=4)
    )


def permit(admin: Admin, revoke: bool = False) -> None:
    if admin.role != "owner" and not (revoke and admin.role == "operator"):
        raise ApiError(403, "enterprise_forbidden", "Access denied")


def changed(row: Any) -> None:
    if not row:
        raise ApiError(409, "stale_version", "Refresh and retry")


@router.patch("/api/admin/mcp-service")
def update_policy(payload: Policy, request: Request, actor: Actor) -> dict[str, Any]:
    permit(actor)
    if len(set(payload.tools)) != len(payload.tools) or set(payload.tools) - MODELS.keys():
        raise ApiError(422, "invalid_tools", "Invalid tool set")
    with request.app.state.services.management.connection() as conn:
        row = conn.execute(
            """UPDATE mcp_policy SET enabled=%s,tools=%s,actor=%s,version=version+1,updated_at=now()
        WHERE version=%s RETURNING enabled,tools,version""",
            (payload.enabled, payload.tools, actor.id, payload.version),
        ).fetchone()
        changed(row)
        record(
            conn,
            request_id=request.state.request_id,
            actor="administrator:" + actor.id,
            action="enterprise.policy.changed",
            resource="mcp",
            details=row,
        )
        return dict(row)


@router.put("/api/admin/enterprise-visibility")
def visibility(payload: Visibility, request: Request, actor: Actor) -> dict[str, Any]:
    permit(actor)
    sv = request.app.state.services
    with sv.management.connection() as conn:
        row = conn.execute(
            """INSERT INTO enterprise_visibility(source,schema,object_name,discoverable)
         SELECT %s,schema,object_name,%s FROM approved_objects WHERE schema=%s AND object_name=%s AND lower(left(schema,3))<>'pg_' AND lower(schema)<>'information_schema'
         ON CONFLICT(source,schema,object_name) DO UPDATE SET discoverable=excluded.discoverable RETURNING generation""",
            (sv.settings.source_id, payload.discoverable, payload.schema_name, payload.table),
        ).fetchone()
        changed(row)
        record(
            conn,
            request_id=request.state.request_id,
            actor="administrator:" + actor.id,
            action="enterprise.visibility",
            resource=str(row["generation"]),
            details=payload.model_dump(),
        )
        return dict(row)


class OABinding(Versioned):
    identity: str = Field(pattern=r"^ou_[a-zA-Z0-9_-]{4,128}$")


@router.put("/api/admin/enterprise-users/{user_id}/oa-binding")
def bind_oa(user_id: UUID, payload: OABinding, request: Request, actor: Actor) -> dict[str, Any]:
    """Only a verified OA open ID can be assigned. Never resolve by display name."""
    permit(actor)
    try:
        return update_mapping(user_id, payload, request, actor)
    except UniqueViolation:
        raise ApiError(409, "mapping_conflict", "OA mapping already used") from None


def update_mapping(
    user_id: UUID, payload: OABinding, request: Request, actor: Actor
) -> dict[str, Any]:
    with request.app.state.services.management.connection() as conn:
        row = conn.execute(
            """UPDATE enterprise_users SET oa_identity=%s,version=version+1
            WHERE id=%s AND version=%s AND enabled AND directory_active
            AND NOT EXISTS (SELECT 1 FROM enterprise_applications
            WHERE employee=%s AND state IN ('queued','submitted','approved_pending_grant','review'))
            RETURNING version""",
            (payload.identity, user_id, payload.version, user_id),
        ).fetchone()
        changed(row)
        record(
            conn,
            request_id=request.state.request_id,
            actor="administrator:" + actor.id,
            action="enterprise.oa.bound",
            resource=str(user_id),
            details={"version": row["version"]},
        )
        return dict(row)


@router.patch("/api/admin/enterprise-users/{user_id}")
def change_user(
    user_id: UUID, payload: EmployeeStatus, request: Request, actor: Actor
) -> dict[str, Any]:
    permit(actor)
    with request.app.state.services.management.connection() as conn:
        row = conn.execute(
            """UPDATE enterprise_users SET enabled=%s,version=version+1,login_after=clock_timestamp()
         WHERE id=%s AND version=%s AND enabled<>%s AND (NOT %s OR directory_active) RETURNING version""",
            (payload.enabled, user_id, payload.version, payload.enabled, payload.enabled),
        ).fetchone()
        changed(row)
        conn.execute(
            "UPDATE enterprise_instances SET revoked_at=now() WHERE employee=%s AND revoked_at IS NULL",
            (user_id,),
        )
        record(
            conn,
            request_id=request.state.request_id,
            actor="administrator:" + actor.id,
            action="enterprise.user.changed",
            resource=str(user_id),
            details={"enabled": payload.enabled, "version": row["version"]},
        )
        return dict(row)


@router.post("/api/admin/enterprise-users/{user_id}/grants", status_code=201)
def grant(user_id: UUID, payload: Direct, request: Request, actor: Actor) -> dict[str, Any]:
    permit(actor)
    sv = request.app.state.services
    with sv.management.connection() as conn:
        changed(
            conn.execute(
                """UPDATE enterprise_users SET version=version+1 WHERE id=%s AND version=%s AND enabled AND directory_active RETURNING id""",
                (user_id, payload.version),
            ).fetchone()
        )
        row = conn.execute(
            """INSERT INTO enterprise_grants(employee,source,schema,object_name,generation,actor,reason)
           SELECT %s,v.source,v.schema,v.object_name,v.generation,%s,%s FROM enterprise_visibility v
           WHERE v.source=%s AND v.schema=%s AND v.object_name=%s AND lower(left(schema,3))<>'pg_' AND lower(schema)<>'information_schema'
           AND NOT EXISTS(SELECT FROM enterprise_applications a WHERE a.employee=%s AND v.generation=a.generation
           AND state IN ('queued','submitted','approved_pending_grant','review')) FOR SHARE OF v
           ON CONFLICT DO NOTHING RETURNING id""",
            (
                user_id,
                "administrator:" + actor.id,
                payload.reason,
                sv.settings.source_id,
                payload.schema_name,
                payload.table,
                user_id,
            ),
        ).fetchone()
        changed(row)
        record(
            conn,
            request_id=request.state.request_id,
            actor="administrator:" + actor.id,
            action="enterprise.grant.created",
            resource=str(row["id"]),
            details={"employee": str(user_id), "reason": payload.reason},
        )
        return dict(row)


@router.delete("/api/admin/enterprise-users/{user_id}/grants/{grant_id}/sources/{source_id}")
def revoke(
    user_id: UUID, grant_id: UUID, source_id: UUID, request: Request, actor: Actor, version: Version
) -> dict[str, Any]:
    permit(actor, True)
    with request.app.state.services.management.connection() as conn:
        changed(
            conn.execute(
                "UPDATE enterprise_users SET version=version+1 WHERE id=%s AND version=%s RETURNING id",
                (user_id, version),
            ).fetchone()
        )
        row = conn.execute(
            """UPDATE enterprise_grants SET revoked_at=now(),version=version+1
         WHERE employee=%s AND id=%s AND generation=%s AND revoked_at IS NULL RETURNING schema,object_name,generation""",
            (user_id, grant_id, source_id),
        ).fetchone()
        changed(row)
        left = conn.execute(
            "SELECT count(*) AS remaining FROM enterprise_access WHERE employee=%s AND generation=%s",
            (user_id, source_id),
        ).fetchone()
        record(
            conn,
            request_id=request.state.request_id,
            actor="administrator:" + actor.id,
            action="enterprise.grant.revoked",
            resource=str(grant_id),
            details={"employee": str(user_id), "remaining": left["remaining"]},
        )
        return dict(left)


@router.post("/api/me/applications", status_code=202)
def apply(payload: Application, request: Request, who: Employee) -> dict[str, Any]:
    return submit(
        request.app.state.services,
        who.employee,
        payload.schema_name,
        payload.table,
        payload.reason,
        payload.submission_key,
    )


def disconnect(request: Request, who: Principal, instance: UUID, web: bool) -> None:
    with request.app.state.services.management.connection() as conn:
        row = conn.execute(
            """UPDATE enterprise_instances SET revoked_at=coalesce(revoked_at,now())
           WHERE id=%s AND employee=%s AND web=%s RETURNING id""",
            (instance, who.employee, web),
        ).fetchone()
        record(
            conn,
            request_id=request.state.request_id,
            actor="employee:" + who.employee,
            action="enterprise.session.revoked" if row else "enterprise.session.denied",
            resource=str(instance),
        )
    if not row:
        raise ApiError(404, "device_unavailable", "Device unavailable")


@router.delete("/api/me/authorizations/{instance}", status_code=204)
def revoke_device(instance: UUID, request: Request, who: Employee) -> None:
    disconnect(request, who, instance, False)


@router.post("/api/me/logout")
def logout(request: Request, who: Employee) -> Response:
    disconnect(request, who, UUID(who.authorization), True)
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, secure=True, httponly=True)
    return response
