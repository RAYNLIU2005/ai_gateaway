from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from pydantic import AwareDatetime
from sqlalchemy import column, func, or_, select, table, text, tuple_, update
from sqlalchemy.orm import Session

from gateway.modules.applications.infrastructure.orm import ExecutionToken, GatewayApp
from gateway.modules.approvals.infrastructure.orm import Approval
from gateway.modules.audit.infrastructure.orm import AuditEvent
from gateway.modules.authorization.contracts import GrantSources
from gateway.modules.authorization.infrastructure.orm import (
    ObjectGrant,
    RegexGrantRule,
    RegexGrantSource,
)
from gateway.modules.catalog.infrastructure.orm import ApprovedObject
from gateway.modules.identity.infrastructure.orm import FeishuSubject

from .. import schemas as s
from ..errors import ApiError, found
from ..grants.service import grant_objects
from .catalog import CatalogSchema, CatalogSearch, read_catalog
from .common import (
    ID,
    RECORD_READ_ROLES,
    Editor,
    EventID,
    Limit,
    Offset,
    SubjectID,
    User,
    event,
    list_page,
    management_session,
    mutation,
    registered_subject_name,
    require,
    services,
)
from .records import audit_detail, audit_summary_query

PERMISSION_ACTIONS = (
    "approval.approved",
    "grant.direct_created",
    "grant.direct_source_added",
    "grant.revoked",
    "grant.direct_source_removed",
    "grant.regex_source_added",
    "grant.regex_source_removed",
    "regex_rule.activated",
    "regex_rule.disabled",
    "regex_rule.oa_approved",
)

PermissionSearch = Annotated[str, Query(max_length=128, pattern=r"^[^\x00]*$")]

router = APIRouter()


@router.get("/objects", response_model=s.Page[s.ApprovedObject])
def objects(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    query = select(ApprovedObject.__table__).order_by(
        ApprovedObject.schema, ApprovedObject.object_name
    )
    return list_page(request, query, limit, offset)


def grant_rows():
    return select(
        ObjectGrant.__table__,
        func.coalesce(
            select(func.jsonb_agg(RegexGrantSource.rule_id))
            .where(RegexGrantSource.grant_id == ObjectGrant.id)
            .scalar_subquery(),
            text("'[]'::jsonb"),
        ).label("regex_rule_ids"),
    )


@router.get("/permissions", response_model=s.Page[s.PermissionRecord])
def grants(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    subject_type: s.SubjectType | None = None,
    subject_search: PermissionSearch = "",
    status: s.PermissionStatus | None = None,
    source: s.PermissionSource | None = None,
):
    require(admin, *RECORD_READ_ROLES)
    query = (
        grant_rows()
        .add_columns(registered_subject_name(ObjectGrant.subject_type, ObjectGrant.subject_id))
        .order_by(ObjectGrant.created_at.desc(), ObjectGrant.id.desc())
    )
    if subject_type is not None:
        query = query.where(ObjectGrant.subject_type == subject_type)
    if term := subject_search.strip():
        keyword = func.lower(term)
        query = query.where(
            or_(
                func.strpos(func.lower(ObjectGrant.subject_id), keyword) > 0,
                func.strpos(
                    func.lower(
                        select(FeishuSubject.name)
                        .where(
                            FeishuSubject.subject_type == ObjectGrant.subject_type,
                            FeishuSubject.subject_id == ObjectGrant.subject_id,
                        )
                        .scalar_subquery()
                    ),
                    keyword,
                )
                > 0,
            )
        )
    if status == "active":
        query = query.where(ObjectGrant.revoked_at.is_(None))
    elif status == "revoked":
        query = query.where(ObjectGrant.revoked_at.is_not(None))
    if source == "direct":
        query = query.where(ObjectGrant.manual_source.is_(True), ObjectGrant.approval_id.is_(None))
    elif source == "approval":
        query = query.where(
            ObjectGrant.manual_source.is_(True), ObjectGrant.approval_id.is_not(None)
        )
    elif source == "regex":
        query = query.where(
            select(RegexGrantSource.grant_id)
            .where(RegexGrantSource.grant_id == ObjectGrant.id)
            .exists()
        )
    return list_page(request, query, limit, offset)


@router.get("/permission-changes", response_model=s.Page[s.AuditSummary])
def permission_changes(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    subject_id: PermissionSearch | None = None,
    subject_type: s.SubjectType | None = None,
    schema_name: CatalogSchema = "",
    object_name: PermissionSearch | None = None,
):
    require(admin, *RECORD_READ_ROLES)
    query = audit_summary_query().where(AuditEvent.action.in_(PERMISSION_ACTIONS))
    if subject_id and subject_type:
        keys = (
            select(ObjectGrant.id)
            .where(ObjectGrant.subject_type == subject_type, ObjectGrant.subject_id == subject_id)
            .union_all(
                select(Approval.id).where(
                    Approval.subject_type == subject_type, Approval.subject_id == subject_id
                ),
                select(RegexGrantRule.id).where(
                    RegexGrantRule.subject_type == subject_type,
                    RegexGrantRule.subject_id == subject_id,
                ),
            )
        )
        query = query.where(
            or_(
                AuditEvent.resource.in_(keys),
                (AuditEvent.resource == subject_id)
                & (AuditEvent.details["subject_type"].astext == subject_type)
                & AuditEvent.action.in_(("grant.direct_created", "grant.direct_source_added")),
                (AuditEvent.details["subject_type"].astext == subject_type)
                & (AuditEvent.details["subject_id"].astext == subject_id),
            )
        )
    elif subject_id or subject_type:
        raise ApiError(422, "incomplete_subject", "Both subject fields are required")
    if schema_name and object_name:
        grant_ids = select(ObjectGrant.id).where(
            ObjectGrant.schema == schema_name, ObjectGrant.object_name == object_name
        )
        approval_ids = select(Approval.id).where(
            Approval.objects.contains([{"schema": schema_name, "object_name": object_name}])
        )
        query = query.where(
            or_(
                AuditEvent.resource.in_(grant_ids),
                AuditEvent.resource.in_(approval_ids),
                grant_ids.where(AuditEvent.details["grant_ids"].has_key(ObjectGrant.id)).exists(),
            )
        )
    elif schema_name or object_name:
        raise ApiError(422, "incomplete_object", "Both object fields are required")
    return list_page(request, query, limit, offset)


@router.get("/permission-changes/{event_id}", response_model=s.AuditEvent)
def get_permission_change(event_id: EventID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    return audit_detail(
        request,
        audit_summary_query().where(
            AuditEvent.id == event_id, AuditEvent.action.in_(PERMISSION_ACTIONS)
        ),
    )


def active_apps(request: Request):
    settings = services(request).settings
    query = (
        select(ExecutionToken.app_id)
        .outerjoin(GatewayApp, GatewayApp.app_id == ExecutionToken.app_id)
        .where(
            ExecutionToken.revoked_at.is_(None),
            ExecutionToken.expires_at > func.statement_timestamp(),
        )
    )
    ready = (
        (GatewayApp.status == "enabled")
        & (GatewayApp.tenant_key == settings.feishu_tenant_key)
        & (GatewayApp.source_id == settings.source_id)
        & (GatewayApp.__table__.c.enabled_capabilities.any("query_sql"))
    )
    return query.where(
        ready if settings.app_registry_required else or_(ready, GatewayApp.app_id.is_(None))
    )


direct_grant_catalog = table(
    "direct_grant_catalog",
    column("schema"),
    column("object_name"),
    column("direct_grant_state"),
)


def register_reviewed_objects(
    session: Session, payload: s.DirectGrantCreate, request: Request, admin: Editor
) -> None:
    keys = {(ref.schema_name, ref.object_name) for ref in payload.objects}
    if len(keys) != len(payload.objects):
        raise ApiError(422, "duplicate_object", "Object names must be unique in a grant batch")
    catalog = direct_grant_catalog
    rows = (
        session.execute(
            select(catalog).where(tuple_(catalog.c.schema, catalog.c.object_name).in_(keys))
        )
        .mappings()
        .all()
    )
    if len(rows) != len(keys):
        raise ApiError(422, "unregistered_object", "An object is not in the current catalog")
    if any(row["direct_grant_state"] == "unsupported" for row in rows):
        raise ApiError(
            422, "unsupported_catalog_object", "An object does not support direct grants"
        )
    pending = [row for row in rows if row["direct_grant_state"] == "review_required"]
    if pending and not payload.confirm_catalog_review:
        raise ApiError(422, "catalog_review_required", "Confirm review of the unregistered objects")
    for row in pending:
        schema, object_name = row["schema"], row["object_name"]
        kind = session.scalar(select(func.register_catalog_object(schema, object_name)))
        if kind is not None:
            event(
                session, request, admin, "object.registered", f"{schema}.{object_name}", kind=kind
            )


@router.get(
    "/feishu-subjects/{subject_type}/{subject_id}/object-grants",
    response_model=s.Page[s.GrantedSubjectObject],
)
def subject_granted_objects(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    search: CatalogSearch = "",
):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        found(session.get(FeishuSubject, (subject_type, subject_id)))
    query = (
        grant_rows()
        .add_columns(ApprovedObject.kind)
        .join(
            ApprovedObject,
            (ObjectGrant.schema == ApprovedObject.schema)
            & (ObjectGrant.object_name == ApprovedObject.object_name),
        )
        .where(
            ObjectGrant.subject_type == subject_type,
            ObjectGrant.subject_id == subject_id,
            ObjectGrant.revoked_at.is_(None),
        )
        .order_by(ObjectGrant.schema, ObjectGrant.object_name)
    )
    if term := search.strip():
        qualified_name = ObjectGrant.schema + "." + ObjectGrant.object_name
        query = query.where(func.strpos(func.lower(qualified_name), func.lower(term)) > 0)
    return list_page(request, query, limit, offset)


@router.get(
    "/feishu-subjects/{subject_type}/{subject_id}/object-catalog",
    response_model=s.ScopedCatalogPage,
)
def subject_grant_catalog(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    search: CatalogSearch = "",
    schema_name: CatalogSchema = "",
    grant_status: s.CatalogGrantStatus = "all",
):
    require(admin, "owner")
    with management_session(request) as session:
        found(session.get(FeishuSubject, (subject_type, subject_id)))
    return read_catalog(
        request,
        limit,
        offset,
        search,
        schema_name,
        (subject_type, subject_id),
        grant_status,
    )


@router.post(
    "/feishu-subjects/{subject_type}/{subject_id}/object-grants",
    status_code=201,
    response_model=s.DirectGrantResult,
    response_model_exclude_none=True,
)
def create_direct_grants(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    payload: s.DirectGrantCreate,
    request: Request,
    admin: Editor,
) -> s.DirectGrantResult:
    require(admin, "owner")
    with mutation(request, admin) as session:
        found(session.get(FeishuSubject, (subject_type, subject_id)))
        if not session.scalar(select(active_apps(request).exists())):
            raise ApiError(
                409,
                "grant_scope_unavailable",
                "No application has an active token or SQL capability",
            )
        register_reviewed_objects(session, payload, request, admin)
        changes = grant_objects(
            session,
            subject_type=subject_type,
            subject_id=subject_id,
            refs=payload.objects,
            approval_id=None,
        )
        for action, ids in (
            ("grant.direct_created", changes.created),
            ("grant.direct_source_added", changes.attached),
        ):
            if ids:
                event(
                    session,
                    request,
                    admin,
                    action,
                    subject_id,
                    subject_type=subject_type,
                    subject_id=subject_id,
                    grant_ids=ids,
                )
        audit_event_id = None
        audit_event_id = event(
            session,
            request,
            admin,
            "grant.batch_saved",
            subject_id,
            subject_type=subject_type,
            created=len(changes.created),
            existing=len(payload.objects) - len(changes.created),
        )
    return s.DirectGrantResult(
        created=len(changes.created),
        existing=len(payload.objects) - len(changes.created),
        audit_event_id=str(audit_event_id) if audit_event_id is not None else None,
    )


def revoke_requested_grants(
    session: Session,
    request: Request,
    admin: Editor,
    rows: list[ObjectGrant],
) -> None:
    for row in rows:
        if row.explicitly_revoked:
            continue  # A retry must not affect access independently restored since this decision.
        if row.revoked_at is not None:
            current = (
                select(ObjectGrant.id)
                .where(
                    ObjectGrant.subject_type == row.subject_type,
                    ObjectGrant.subject_id == row.subject_id,
                    ObjectGrant.schema == row.schema,
                    ObjectGrant.object_name == row.object_name,
                    ObjectGrant.revoked_at.is_(None),
                )
                .exists()
            )
            if session.scalar(select(current)):
                raise ApiError(
                    409, "grant_superseded", "The grant changed; refresh before revoking"
                )
        else:
            session.execute(
                update(ObjectGrant)
                .where(ObjectGrant.id == row.id)
                .values(
                    revoked_at=func.now(),
                    explicitly_revoked=True,
                )
            )
            event(session, request, admin, "grant.revoked", row.id, approval_id=row.approval_id)
        row.explicitly_revoked = True


@router.post("/feishu-subjects/{subject_type}/{subject_id}/object-grants/revoke", status_code=204)
def batch_revoke_subject_grants(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    payload: s.BatchGrantRevoke,
    request: Request,
    admin: Editor,
) -> Response:
    require(admin, "owner", "operator")
    ids = set(payload.grant_ids)
    if len(ids) != len(payload.grant_ids):
        raise ApiError(422, "duplicate_grant", "Grant IDs must be unique in a revoke batch")
    with mutation(request, admin) as session:
        rows = list(
            session.scalars(
                select(ObjectGrant)
                .where(
                    ObjectGrant.subject_type == subject_type,
                    ObjectGrant.subject_id == subject_id,
                    ObjectGrant.id.in_(ids),
                )
                .order_by(ObjectGrant.id)
                .with_for_update()
            )
        )
        if len(rows) != len(ids):
            raise ApiError(404, "not_found", "Record not found")
        revoke_requested_grants(session, request, admin, rows)
    return Response(status_code=204)


@router.delete("/object-grants/{entry_id}", status_code=204)
def revoke_grant(entry_id: ID, request: Request, admin: Editor) -> Response:
    require(admin, "owner", "operator")
    with mutation(request, admin) as session:
        row = found(session.get(ObjectGrant, entry_id, with_for_update=True))
        revoke_requested_grants(session, request, admin, [row])
    return Response(status_code=204)


@router.delete("/object-grants/{entry_id}/direct-source", status_code=204)
def remove_direct(
    entry_id: ID, expected_update: AwareDatetime, request: Request, admin: Editor
) -> Response:
    """Remove only an overlapping direct source. Never fall back to full revocation."""
    from ..grants.reconciliation import SCOPE_LOCK

    require(admin, "owner", "operator")
    with mutation(request, admin) as session:
        session.execute(SCOPE_LOCK)
        row = found(session.get(ObjectGrant, entry_id, with_for_update=True))
        rules = list(
            session.scalars(
                select(RegexGrantSource.rule_id)
                .where(RegexGrantSource.grant_id == entry_id)
                .with_for_update()
            )
        )
        if (
            row.revoked_at
            or row.updated_at != expected_update
            or not GrantSources(row.manual_source, row.approval_id, tuple(rules)).removable_direct
        ):
            raise ApiError(
                409,
                "grant_source_changed",
                "Reload the grant sources before removing a direct source",
            )
        row.manual_source = False
        event(
            session,
            request,
            admin,
            "grant.direct_source_removed",
            row.id,
            remaining_rule_ids=rules,
            subject_id=row.subject_id,
            subject_type=row.subject_type,
        )
    return Response(status_code=204)
