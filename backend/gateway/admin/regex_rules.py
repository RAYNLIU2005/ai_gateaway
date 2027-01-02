"""Subject-level direct grants and app-scoped OA requests for Feishu subjects."""

import json
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import func, literal, literal_column, or_, select, text, true, update
from sqlalchemy.orm import Session

from gateway.modules.applications.infrastructure.orm import ExecutionToken
from gateway.modules.approvals.infrastructure.orm import RegexGrantRequest
from gateway.modules.audit.infrastructure.orm import AuditEvent
from gateway.modules.authorization.infrastructure.orm import (
    ObjectGrant,
    RegexGrantRule,
    RegexGrantSource,
)
from gateway.modules.execution.infrastructure.orm import SqlRequest
from gateway.modules.identity.infrastructure.orm import FeishuSubject

from .. import schemas as s
from ..approvals.service import OPEN_ID, build_named_form, require_oa_scope
from ..errors import ApiError, found
from ..grants.matcher import InvalidPattern, object_matcher
from ..grants.service import detach_sources, eligible_objects
from .common import (
    ID,
    RECORD_READ_ROLES,
    Editor,
    Limit,
    Offset,
    SubjectID,
    User,
    event,
    list_page,
    management_session,
    mutation,
    registered_admin_name,
    registered_subject_name,
    require,
    services,
)
from .permissions import active_apps

router = APIRouter()
BASE = "/feishu-subjects/{subject_type}/{subject_id}/regex-grant-rules"


def validate_pattern(pattern: str) -> None:
    try:
        object_matcher(pattern)
    except InvalidPattern as exc:
        raise ApiError(422, "invalid_regex_pattern", str(exc)) from None


def check_scope(request: Request, session: Session, app_id: str | None, schema: str) -> None:
    settings = services(request).settings
    if schema not in settings.regex_grant_schemas:
        raise ApiError(
            422, "regex_schema_not_allowed", "Schema is not allowed for automatic grants"
        )
    apps = active_apps(request)
    if app_id is not None:
        apps = apps.where(ExecutionToken.app_id == app_id)
    if not session.scalar(select(apps.exists())):
        raise ApiError(409, "grant_scope_unavailable", "This scope has no active execution token")


def get_rule(session: Session, subject_type: str, subject_id: str, rule_id: str) -> RegexGrantRule:
    return found(
        session.scalar(
            select(RegexGrantRule).where(
                RegexGrantRule.id == rule_id,
                RegexGrantRule.subject_type == subject_type,
                RegexGrantRule.subject_id == subject_id,
            )
        )
    )


def rule_rows(request: Request):
    config = services(request).settings
    latest = (
        select(
            RegexGrantRequest.pattern.label("requested_pattern"),
            RegexGrantRequest.status.label("oa_status"),
            RegexGrantRequest.oa_instance_code,
            RegexGrantRequest.oa_error,
        )
        .where(RegexGrantRequest.rule_id == RegexGrantRule.id)
        .order_by(RegexGrantRequest.created_at.desc(), RegexGrantRequest.id.desc())
        .limit(1)
        .lateral()
    )
    allowed = (
        RegexGrantRule.schema.in_(config.regex_grant_schemas)
        if config.regex_grant_schemas
        else literal(False)
    )
    return select(
        RegexGrantRule.__table__,
        *latest.c,
        allowed.label("schema_allowed"),
        literal_column("(SELECT status FROM catalog_sync_state WHERE id=1)").label(
            "catalog_status"
        ),
    ).outerjoin(latest, true())


def serialize_rule(request: Request, session: Session, rule: RegexGrantRule) -> s.RegexGrantRule:
    session.flush()
    return s.RegexGrantRule.model_validate(
        session.execute(rule_rows(request).where(RegexGrantRule.id == rule.id)).mappings().one()
    )


def rule_applicant(session: Session, rule: RegexGrantRule, tenant_key: str) -> str:
    if rule.subject_type == "person":
        applicant = session.execute(
            text(
                "SELECT open_id FROM feishu_user_mapping "
                "WHERE union_id=:union_id AND app_id=:app_id AND disabled_at IS NULL"
            ),
            {"union_id": rule.subject_id, "app_id": rule.app_id},
        ).scalar_one_or_none()
        if applicant is None:
            applicant = rule.subject_id
        if OPEN_ID.fullmatch(applicant) is None:
            raise ApiError(422, "invalid_oa_applicant", "The personal subject has no app mapping")
        return applicant
    applicant = session.scalar(
        select(SqlRequest.sender_open_id)
        .where(
            SqlRequest.app_id == rule.app_id,
            SqlRequest.tenant_key == tenant_key,
            SqlRequest.chat_type == "group",
            SqlRequest.chat_id == rule.subject_id,
            SqlRequest.status == "succeeded",
            SqlRequest.token_id.is_not(None),
            SqlRequest.finished_at.is_not(None),
            SqlRequest.sender_open_id.regexp_match(r"^ou_[0-9a-fA-F]{32}$"),
        )
        .order_by(
            SqlRequest.finished_at.desc(),
            SqlRequest.created_at.desc(),
            SqlRequest.request_id.desc(),
        )
        .limit(1)
    )
    if applicant is None:
        raise ApiError(
            409,
            "regex_oa_group_applicant_unavailable",
            "The group has no successful Agent SQL execution with a valid Feishu sender",
        )
    return applicant


def new_rule(
    session: Session, subject_type: str, subject_id: str, app_id: str | None, schema: str
) -> RegexGrantRule:
    found(session.get(FeishuSubject, (subject_type, subject_id)))
    rule = RegexGrantRule(
        id=uuid4().hex,
        subject_type=subject_type,
        subject_id=subject_id,
        app_id=app_id,
        schema=schema,
        generation=1,
    )
    session.add(rule)
    return rule


def queue(
    request: Request,
    session: Session,
    rule: RegexGrantRule,
    pattern: str,
    reason: str,
    *,
    admin: Editor | None = None,
    agent: tuple[str, s.FeishuContext] | None = None,
) -> RegexGrantRequest:
    settings = services(request).settings
    if not settings.regex_grant_oa_enabled:
        raise ApiError(
            503, "regex_oa_disabled", "Feishu OA for regex grant rules is not configured"
        )
    if rule.app_id is None:
        raise ApiError(422, "oa_app_required", "OA requests require a Feishu application")
    config = require_oa_scope(settings.feishu_oa, rule.app_id)
    applicant = (
        agent[1].sender_open_id
        if agent
        else rule_applicant(session, rule, settings.feishu_tenant_key)
    )
    if OPEN_ID.fullmatch(applicant) is None:
        raise ApiError(422, "invalid_oa_applicant", "An app-scoped Feishu open_id is required")
    frozen = {
        "rule_id": rule.id,
        "generation": rule.generation,
        "scope": "当前及未来匹配对象",
        "tenant_key": settings.feishu_tenant_key,
        "app_id": rule.app_id,
        "subject_type": rule.subject_type,
        "subject_id": rule.subject_id,
        "schema": rule.schema,
        "pattern": pattern,
        "reason": reason,
        "operation": "创建正则规则",
    }
    session.flush()  # The OA request references this rule.
    job = RegexGrantRequest(
        id=uuid4().hex,
        rule_id=rule.id,
        generation=rule.generation,
        operation="set_pattern",
        pattern=pattern,
        reason=reason,
        requested_by=admin.id if admin else None,
        oa_token_id=agent[0] if agent else None,
        oa_chat_id=agent[1].chat_id if agent else None,
        oa_message_id=agent[1].message_id if agent else None,
        app_id=rule.app_id,
        tenant_key=settings.feishu_tenant_key,
        oa_definition_code=config.approval_code,
        oa_applicant_open_id=applicant,
        oa_form=build_named_form(
            config,
            rule.subject_type,
            rule.subject_id,
            ("网关管理员代发正则授权申请。\n" if admin else "Agent 正则授权申请。\n")
            + json.dumps(frozen, ensure_ascii=False, indent=2),
            [f"正则：{rule.schema}.{pattern}"],
        ),
    )
    session.add(job)
    details: dict[str, Any] = {
        "oa_request_id": job.id,
        "generation": rule.generation,
        "app_id": rule.app_id,
        "subject_type": rule.subject_type,
        "subject_id": rule.subject_id,
        "schema": rule.schema,
        "pattern": pattern,
        "operation": job.operation,
    }
    if admin:
        event(session, request, admin, "regex_rule.oa_requested", rule.id, **details)
    else:
        assert agent is not None
        session.add(
            AuditEvent(
                request_id=request.state.request_id,
                actor=f"agent:{agent[0]}",
                action="regex_rule.oa_requested",
                resource=rule.id,
                details=details,
            )
        )
        session.flush()
    return job


def approval_rows():
    return select(
        RegexGrantRequest.id,
        RegexGrantRequest.rule_id,
        RegexGrantRequest.generation,
        RegexGrantRequest.pattern,
        RegexGrantRequest.operation,
        RegexGrantRequest.object_name,
        RegexGrantRequest.status,
        RegexGrantRequest.app_id,
        RegexGrantRequest.requested_by,
        registered_admin_name(RegexGrantRequest.requested_by),
        RegexGrantRequest.oa_applicant_open_id,
        RegexGrantRequest.reason,
        RegexGrantRequest.oa_instance_code,
        RegexGrantRequest.oa_error,
        RegexGrantRequest.created_at,
        RegexGrantRequest.decided_at,
        RegexGrantRule.subject_type,
        RegexGrantRule.subject_id,
        registered_subject_name(RegexGrantRule.subject_type, RegexGrantRule.subject_id),
        RegexGrantRule.schema,
    ).join(RegexGrantRule, RegexGrantRule.id == RegexGrantRequest.rule_id)


@router.get("/regex-approvals", response_model=s.Page[s.RegexApprovalSummary])
def approvals(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    subject_id: str | None = Query(None, min_length=1, max_length=256),
    subject_type: s.SubjectType | None = None,
    pending: bool = False,
    view: s.ApprovalView | None = None,
):
    require(admin, *RECORD_READ_ROLES)
    query = approval_rows()
    if subject_id:
        query = query.where(RegexGrantRule.subject_id == subject_id)
    if subject_type:
        query = query.where(RegexGrantRule.subject_type == subject_type)
    if pending:
        query = query.where(RegexGrantRequest.status == "pending")
    if view:
        has_error = or_(
            RegexGrantRequest.status == "blocked", RegexGrantRequest.oa_error.is_not(None)
        )
        if view == "pending":
            query = query.where(RegexGrantRequest.status == "pending", has_error.is_not(True))
        elif view == "synced":
            query = query.where(RegexGrantRequest.status == "approved")
        elif view == "rejected":
            query = query.where(
                RegexGrantRequest.status.in_(("rejected", "canceled", "deleted")),
                has_error.is_not(True),
            )
        else:
            query = query.where(has_error)
    return list_page(
        request,
        query.order_by(RegexGrantRequest.created_at.desc(), RegexGrantRequest.id.desc()),
        limit,
        offset,
    )


@router.get("/regex-approvals/{entry_id}", response_model=s.RegexApprovalRecord)
def approval(entry_id: ID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        return found(
            session.execute(approval_rows().where(RegexGrantRequest.id == entry_id))
            .mappings()
            .one_or_none()
        )


@router.post("/regex-approvals", status_code=202, response_model=s.RegexApprovalRecord)
def request_approval(payload: s.RegexApprovalCreate, request: Request, admin: Editor):
    require(admin, "owner", "operator")
    validate_pattern(payload.pattern)
    with mutation(request, admin) as session:
        check_scope(request, session, payload.app_id, payload.schema_name)
        rule = new_rule(
            session, payload.subject_type, payload.subject_id, payload.app_id, payload.schema_name
        )
        job = queue(request, session, rule, payload.pattern, payload.reason, admin=admin)
        return (
            session.execute(approval_rows().where(RegexGrantRequest.id == job.id)).mappings().one()
        )


@router.get("/regex-grant-options", response_model=s.RegexGrantOptions)
def options(request: Request, admin: User) -> s.RegexGrantOptions:
    require(admin, "owner", "operator")
    settings = services(request).settings
    with management_session(request) as session:
        apps = list(
            session.scalars(active_apps(request).distinct().order_by(ExecutionToken.app_id))
        )
    app_id = (
        settings.feishu_oa.app_id
        if settings.feishu_oa is not None
        and settings.regex_grant_oa_enabled
        and settings.feishu_oa.app_id in apps
        else None
    )
    return s.RegexGrantOptions(app_id=app_id, apps=apps, schemas=list(settings.regex_grant_schemas))


@router.get("/regex-grant-rules", response_model=s.Page[s.RegexGrantRuleSummary])
def all_rules(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    query = rule_rows(request).add_columns(
        registered_subject_name(RegexGrantRule.subject_type, RegexGrantRule.subject_id)
    )
    return list_page(
        request,
        query.order_by(RegexGrantRule.created_at.desc(), RegexGrantRule.id.desc()),
        limit,
        offset,
    )


@router.get(BASE, response_model=s.Page[s.RegexGrantRule])
def rules(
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
        rule_rows(request)
        .where(
            RegexGrantRule.subject_type == subject_type,
            RegexGrantRule.subject_id == subject_id,
        )
        .order_by(RegexGrantRule.created_at.desc(), RegexGrantRule.id.desc())
    )
    return list_page(request, query, limit, offset)


@router.post(BASE + "/preview", response_model=s.Page[s.RegexGrantPreviewObject])
def preview(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    payload: s.RegexGrantPreviewInput,
    request: Request,
    admin: Editor,
    limit: Limit = 25,
    offset: Offset = 0,
):
    require(admin, "owner", "operator")
    validate_pattern(payload.pattern)
    with management_session(request) as session, session.begin():
        found(session.get(FeishuSubject, (subject_type, subject_id)))
        check_scope(request, session, payload.app_id, payload.schema_name)
        matched = eligible_objects(session, payload.schema_name, payload.pattern)
        grant_rows = session.execute(
            select(ObjectGrant.object_name, ObjectGrant.revoked_at).where(
                ObjectGrant.subject_type == subject_type,
                ObjectGrant.subject_id == subject_id,
                ObjectGrant.schema == payload.schema_name,
            )
        ).all()
        effective = {row.object_name for row in grant_rows if row.revoked_at is None}
        revoked = {row.object_name for row in grant_rows if row.revoked_at is not None}
    return {
        "limit": limit,
        "offset": offset,
        "total": len(matched),
        "items": [
            {
                "object_name": name,
                "kind": kind,
                "previously_revoked": name in revoked,
                "state": "effective" if name in effective else "will_grant",
            }
            for name, kind in matched[offset : offset + limit]
        ],
    }


@router.post(
    BASE,
    status_code=201,
    response_model=s.RegexGrantRule,
    description="Save an owner-managed rule directly without submitting OA.",
)
def create(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    payload: s.RegexGrantCreate,
    request: Request,
    admin: Editor,
) -> s.RegexGrantRule:
    require(admin, "owner")
    validate_pattern(payload.pattern)
    with mutation(request, admin) as session:
        check_scope(request, session, None, payload.schema_name)
        rule = new_rule(session, subject_type, subject_id, None, payload.schema_name)
        save_direct(request, session, admin, rule, payload.pattern)
        return serialize_rule(request, session, rule)


def reconcile_scope(request: Request, session: Session, rule: RegexGrantRule) -> None:
    from ..grants.reconciliation import reconcile, scope_of

    reconcile(session, services(request).settings, scope_of(rule))


def save_direct(
    request: Request, session: Session, admin: Editor, rule: RegexGrantRule, pattern: str
) -> None:
    if (
        session.scalar(
            select(RegexGrantRequest.id).where(
                RegexGrantRequest.rule_id == rule.id, RegexGrantRequest.status == "pending"
            )
        )
        is not None
    ):
        raise ApiError(409, "regex_rule_change_pending", "A rule change is already pending")
    rule.approved_pattern = pattern
    event(
        session,
        request,
        admin,
        "regex_rule.saved_directly",
        rule.id,
        generation=rule.generation,
        subject_type=rule.subject_type,
        subject_id=rule.subject_id,
        app_id=rule.app_id,
        schema=rule.schema,
        pattern=pattern,
    )
    reconcile_scope(request, session, rule)


@router.patch(BASE + "/{rule_id}", response_model=s.RegexGrantRule)
def change(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    rule_id: ID,
    payload: s.RegexGrantChange,
    request: Request,
    admin: Editor,
) -> s.RegexGrantRule:
    require(admin, "owner")
    validate_pattern(payload.pattern)
    with mutation(request, admin) as session:
        rule = get_rule(session, subject_type, subject_id, rule_id)
        check_scope(request, session, rule.app_id, rule.schema)
        rule.generation += 1
        save_direct(request, session, admin, rule, payload.pattern)
        return serialize_rule(request, session, rule)


@router.delete(BASE + "/{rule_id}", status_code=204)
def disable(
    subject_type: s.SubjectType, subject_id: SubjectID, rule_id: ID, request: Request, admin: Editor
) -> Response:
    require(admin, "owner")
    with mutation(request, admin) as session:
        rule = get_rule(session, subject_type, subject_id, rule_id)
        rule.generation += 1
        rule.active_pattern = rule.active_generation = rule.approved_pattern = None
        rule.last_snapshot_at = None
        rule.last_sync_error = None
        session.execute(
            update(RegexGrantRequest)
            .where(RegexGrantRequest.rule_id == rule.id, RegexGrantRequest.status == "pending")
            .values(status="canceled", decided_at=func.now(), oa_next_attempt_at=None)
        )
        detach_sources(session, RegexGrantSource.rule_id == rule.id, reason="rule_disabled")
        event(session, request, admin, "regex_rule.disabled", rule.id, generation=rule.generation)
    return Response(status_code=204)


@router.get(BASE + "/{rule_id}/requests", response_model=s.Page[s.RegexGrantRequest])
def requests(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    rule_id: ID,
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        get_rule(session, subject_type, subject_id, rule_id)
    query = (
        select(RegexGrantRequest.__table__)
        .where(RegexGrantRequest.rule_id == rule_id)
        .order_by(RegexGrantRequest.created_at.desc(), RegexGrantRequest.id.desc())
    )
    return list_page(request, query, limit, offset)
