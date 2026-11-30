from __future__ import annotations

from fastapi import APIRouter, Request, Response
from sqlalchemy import column, func, literal, select, table, text, tuple_, update
from sqlalchemy.orm import Session

from .. import schemas as s
from ..errors import ApiError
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
    found,
    list_page,
    management_session,
    mutation,
    require,
    services,
)
from .grant_service import exclude_automatic, grant_key, grant_objects
from .models import (
    ApprovedObject,
    AuditEvent,
    ExecutionToken,
    FeishuSubject,
    ObjectGrant,
    RegexGrantExclusion,
    RegexGrantSource,
)
from .records import audit_summary_query

PERMISSION_ACTIONS = (
    "approval.approved",
    "grant.direct_created",
    "grant.revoked",
    "grant.regex_source_added",
    "grant.regex_source_removed",
    "regex_rule.activated",
    "regex_rule.disabled",
    "regex_rule.object_excluded",
    "regex_rule.oa_approved",
)

router = APIRouter()


@router.get("/objects", response_model=s.Page[s.ApprovedObject])
def objects(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    query = select(ApprovedObject.__table__).order_by(
        ApprovedObject.schema, ApprovedObject.object_name
    )
    return list_page(request, query, limit, offset)


def grant_rows(request: Request):
    return select(
        ObjectGrant.__table__,
        literal(services(request).settings.feishu_tenant_key).label("tenant_key"),
        func.coalesce(
            select(func.jsonb_agg(RegexGrantSource.rule_id))
            .where(RegexGrantSource.grant_id == ObjectGrant.id)
            .scalar_subquery(),
            text("'[]'::jsonb"),
        ).label("regex_rule_ids"),
        select(RegexGrantExclusion.object_name)
        .where(
            RegexGrantExclusion.subject_type == ObjectGrant.subject_type,
            RegexGrantExclusion.subject_id == ObjectGrant.subject_id,
            RegexGrantExclusion.app_id == ObjectGrant.app_id,
            RegexGrantExclusion.schema == ObjectGrant.schema,
            RegexGrantExclusion.object_name == ObjectGrant.object_name,
        )
        .exists()
        .label("automatic_excluded"),
    )


@router.get("/permissions", response_model=s.Page[s.Grant])
def grants(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    query = grant_rows(request).order_by(ObjectGrant.created_at.desc(), ObjectGrant.id.desc())
    return list_page(request, query, limit, offset)


@router.get("/permission-changes", response_model=s.Page[s.AuditSummary])
def permission_changes(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    query = audit_summary_query().where(AuditEvent.action.in_(PERMISSION_ACTIONS))
    return list_page(request, query, limit, offset)


@router.get("/permission-changes/{event_id}", response_model=s.AuditEvent)
def get_permission_change(event_id: EventID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        return found(
            session.scalar(
                select(AuditEvent).where(
                    AuditEvent.id == event_id,
                    AuditEvent.action.in_(PERMISSION_ACTIONS),
                )
            )
        )


def active_apps():
    return select(ExecutionToken.app_id).where(
        ExecutionToken.revoked_at.is_(None),
        ExecutionToken.expires_at > func.statement_timestamp(),
    )


@router.get("/object-grants/scopes", response_model=list[s.GrantScope])
def grant_scopes(request: Request, admin: User):
    require(admin, "owner")
    with management_session(request) as session:
        return (
            session.execute(
                active_apps()
                .add_columns(
                    literal(services(request).settings.feishu_tenant_key).label("tenant_key")
                )
                .distinct()
                .order_by(ExecutionToken.app_id)
            )
            .mappings()
            .all()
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
        kind = session.scalar(select(func.gateway.register_catalog_object(schema, object_name)))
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
):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        found(session.get(FeishuSubject, (subject_type, subject_id)))
    query = (
        grant_rows(request)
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
        .order_by(ObjectGrant.schema, ObjectGrant.object_name, ObjectGrant.app_id)
    )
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
    app_id: s.Identifier,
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
        (subject_type, subject_id, app_id),
        grant_status,
    )


@router.post(
    "/feishu-subjects/{subject_type}/{subject_id}/object-grants",
    status_code=201,
    response_model=s.DirectGrantResult,
)
def create_direct_grants(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    payload: s.DirectGrantCreate,
    request: Request,
    admin: Editor,
) -> s.DirectGrantResult:
    require(admin, "owner")
    tenant_key = services(request).settings.feishu_tenant_key
    with mutation(request, admin) as session:
        found(session.get(FeishuSubject, (subject_type, subject_id)))
        scope_exists = active_apps().where(ExecutionToken.app_id == payload.app_id).exists()
        if not session.scalar(select(scope_exists)):
            raise ApiError(
                409, "grant_scope_unavailable", "This scope has no active execution token"
            )
        register_reviewed_objects(session, payload, request, admin)
        ids = grant_objects(
            session,
            subject_type=subject_type,
            subject_id=subject_id,
            app_id=payload.app_id,
            refs=payload.objects,
            approval_id=None,
        )
        if ids:
            event(
                session,
                request,
                admin,
                "grant.direct_created",
                subject_id,
                subject_type=subject_type,
                app_id=payload.app_id,
                tenant_key=tenant_key,
                grant_ids=ids,
            )
    return s.DirectGrantResult(created=len(ids), existing=len(payload.objects) - len(ids))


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
        scope = (
            ObjectGrant.subject_type == subject_type,
            ObjectGrant.subject_id == subject_id,
            ObjectGrant.id.in_(ids),
        )
        # Include historical rows in validation so retries are idempotent.
        if len(session.scalars(select(ObjectGrant.id).where(*scope)).all()) != len(ids):
            raise ApiError(404, "not_found", "Record not found")
        rows = session.execute(
            update(ObjectGrant)
            .where(*scope, ObjectGrant.revoked_at.is_(None))
            .values(revoked_at=func.now())
            .returning(ObjectGrant)
        )
        for row in rows.scalars():
            if exclude_automatic(session, grant_key(row)):
                event(
                    session,
                    request,
                    admin,
                    "regex_rule.object_excluded",
                    row.id,
                    key=grant_key(row),
                )
            event(session, request, admin, "grant.revoked", row.id, approval_id=row.approval_id)
    return Response(status_code=204)


@router.delete("/object-grants/{entry_id}", status_code=204)
def revoke_grant(entry_id: ID, request: Request, admin: Editor) -> Response:
    require(admin, "owner", "operator")
    with mutation(request, admin) as session:
        # Registry removal can revoke a grant independently of the admin mutation lock.
        row = session.execute(
            update(ObjectGrant)
            .where(ObjectGrant.id == entry_id, ObjectGrant.revoked_at.is_(None))
            .values(revoked_at=func.now())
            .returning(ObjectGrant)
        ).scalar_one_or_none()
        if row is None:
            found(session.get(ObjectGrant, entry_id))
        else:
            if exclude_automatic(session, grant_key(row)):
                event(
                    session,
                    request,
                    admin,
                    "regex_rule.object_excluded",
                    row.id,
                    key=grant_key(row),
                )
            event(session, request, admin, "grant.revoked", entry_id, approval_id=row.approval_id)
    return Response(status_code=204)
