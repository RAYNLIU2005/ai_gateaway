"""Owner-managed OA-backed automatic grants for registered Feishu subjects."""

import json
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Request, Response
from sqlalchemy import func, literal, literal_column, select, true, update
from sqlalchemy.orm import Session

from .. import schemas as s
from ..errors import ApiError
from ..regex_matcher import InvalidPattern, object_matcher
from .approval_service import OPEN_ID, build_named_form, require_oa_scope
from .common import (
    ID,
    RECORD_READ_ROLES,
    Editor,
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
from .grant_service import detach_sources, eligible_objects, exclude_automatic
from .models import (
    ExecutionToken,
    FeishuSubject,
    ObjectGrant,
    RegexGrantExclusion,
    RegexGrantRequest,
    RegexGrantRule,
    RegexGrantSource,
    SqlRequest,
)
from .permissions import active_apps

router = APIRouter()
BASE = "/feishu-subjects/{subject_type}/{subject_id}/regex-grant-rules"


def validate_pattern(pattern: str) -> None:
    try:
        object_matcher(pattern)
    except InvalidPattern as exc:
        raise ApiError(422, "invalid_regex_pattern", str(exc)) from None


def check_scope(request: Request, session: Session, app_id: str, schema: str) -> None:
    settings = services(request).settings
    if schema not in settings.regex_grant_schemas:
        raise ApiError(
            422, "regex_schema_not_allowed", "Schema is not allowed for automatic grants"
        )
    require_oa_scope(settings.feishu_oa, app_id)
    if not session.scalar(select(active_apps().where(ExecutionToken.app_id == app_id).exists())):
        raise ApiError(409, "grant_scope_unavailable", "This scope has no active execution token")


def rule_scope(model: type[RegexGrantExclusion], rule: RegexGrantRule) -> tuple[Any, ...]:
    return (
        model.subject_type == rule.subject_type,
        model.subject_id == rule.subject_id,
        model.app_id == rule.app_id,
        model.schema == rule.schema,
    )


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
        literal_column("(SELECT status FROM gateway.catalog_sync_state WHERE id=1)").label(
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
        if OPEN_ID.fullmatch(rule.subject_id) is None:
            raise ApiError(422, "invalid_oa_applicant", "An app-scoped Feishu open_id is required")
        return rule.subject_id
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


def queue(
    request: Request,
    session: Session,
    admin: Editor,
    rule: RegexGrantRule,
    pattern: str,
    object_name: str | None = None,
) -> None:
    settings = services(request).settings
    if not settings.regex_grant_oa_enabled:
        raise ApiError(
            503, "regex_oa_disabled", "Feishu OA for regex grant rules is not configured"
        )
    config = require_oa_scope(settings.feishu_oa, rule.app_id)
    if rule.approved_pattern is not None or session.scalar(
        select(
            select(RegexGrantRequest.id)
            .where(RegexGrantRequest.rule_id == rule.id, RegexGrantRequest.status == "pending")
            .exists()
        )
    ):
        raise ApiError(409, "regex_rule_change_pending", "A rule change is already pending")
    operation = "restore" if object_name else "set_pattern"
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
        "operation": "移除排除（该范围内所有已批规则）" if object_name else "创建或替换正则规则",
        "excluded_object_to_restore": object_name,
    }
    job = RegexGrantRequest(
        id=uuid4().hex,
        rule_id=rule.id,
        generation=rule.generation,
        operation=operation,
        pattern=pattern,
        object_name=object_name,
        requested_by=admin.id,
        app_id=rule.app_id,
        tenant_key=settings.feishu_tenant_key,
        oa_definition_code=config.approval_code,
        oa_applicant_open_id=rule_applicant(session, rule, settings.feishu_tenant_key),
        oa_form=build_named_form(
            config,
            rule.subject_type,
            rule.subject_id,
            "网关管理员代发正则授权申请。\n" + json.dumps(frozen, ensure_ascii=False, indent=2),
            [
                f"正则：{rule.schema}.{pattern}"
                if object_name is None
                else f"恢复：{rule.schema}.{object_name}"
            ],
        ),
    )
    session.add(job)
    event(
        session,
        request,
        admin,
        "regex_rule.oa_requested",
        rule.id,
        oa_request_id=job.id,
        generation=rule.generation,
        app_id=rule.app_id,
        subject_type=rule.subject_type,
        subject_id=rule.subject_id,
        schema=rule.schema,
        pattern=pattern,
        operation=operation,
        object_name=object_name,
    )


@router.get("/regex-grant-options", response_model=s.RegexGrantOptions)
def options(request: Request, admin: User) -> s.RegexGrantOptions:
    require(admin, "owner")
    settings = services(request).settings
    app_id = (
        settings.feishu_oa.app_id
        if settings.feishu_oa is not None and settings.regex_grant_oa_enabled
        else None
    )
    return s.RegexGrantOptions(app_id=app_id, schemas=list(settings.regex_grant_schemas))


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
    require(admin, "owner")
    validate_pattern(payload.pattern)
    with management_session(request) as session, session.begin():
        found(session.get(FeishuSubject, (subject_type, subject_id)))
        check_scope(request, session, payload.app_id, payload.schema_name)
        matched = eligible_objects(session, payload.schema_name, payload.pattern)
        grant_rows = session.execute(
            select(ObjectGrant.object_name, ObjectGrant.revoked_at).where(
                ObjectGrant.subject_type == subject_type,
                ObjectGrant.subject_id == subject_id,
                ObjectGrant.app_id == payload.app_id,
                ObjectGrant.schema == payload.schema_name,
            )
        ).all()
        effective = {row.object_name for row in grant_rows if row.revoked_at is None}
        revoked = {row.object_name for row in grant_rows if row.revoked_at is not None}
        excluded = set(
            session.scalars(
                select(RegexGrantExclusion.object_name).where(
                    RegexGrantExclusion.subject_type == subject_type,
                    RegexGrantExclusion.subject_id == subject_id,
                    RegexGrantExclusion.app_id == payload.app_id,
                    RegexGrantExclusion.schema == payload.schema_name,
                )
            )
        )
    return {
        "limit": limit,
        "offset": offset,
        "total": len(matched),
        "items": [
            {
                "object_name": name,
                "kind": kind,
                "previously_revoked": name in revoked,
                "state": "excluded"
                if name in excluded
                else "effective"
                if name in effective
                else "will_grant",
            }
            for name, kind in matched[offset : offset + limit]
        ],
    }


@router.post(
    BASE,
    status_code=202,
    response_model=s.RegexGrantRule,
    description=(
        "Queue an owner-managed regex rule using the existing Feishu OA definition. "
        "The applicant is frozen from the registered person or the latest successful "
        "Agent SQL request in the same app, tenant, and group."
    ),
    responses={
        409: {"model": s.ErrorResponse, "description": "Scope or group applicant unavailable"}
    },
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
        found(session.get(FeishuSubject, (subject_type, subject_id)))
        check_scope(request, session, payload.app_id, payload.schema_name)
        rule = RegexGrantRule(
            id=uuid4().hex,
            subject_type=subject_type,
            subject_id=subject_id,
            app_id=payload.app_id,
            schema=payload.schema_name,
            generation=1,
        )
        session.add(rule)
        session.flush()
        for name in sorted(set(payload.exclude_objects)):
            if exclude_automatic(
                session, (subject_type, subject_id, rule.app_id, rule.schema, name)
            ):
                event(
                    session, request, admin, "regex_rule.object_excluded", rule.id, object_name=name
                )
        queue(request, session, admin, rule, payload.pattern)
        return serialize_rule(request, session, rule)


@router.patch(BASE + "/{rule_id}", status_code=202, response_model=s.RegexGrantRule)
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
        queue(request, session, admin, rule, payload.pattern)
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


@router.get(BASE + "/{rule_id}/exclusions", response_model=s.Page[s.RegexGrantExclusion])
def exclusions(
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
        rule = get_rule(session, subject_type, subject_id, rule_id)
    return list_page(
        request,
        select(RegexGrantExclusion.__table__)
        .where(*rule_scope(RegexGrantExclusion, rule))
        .order_by(RegexGrantExclusion.object_name),
        limit,
        offset,
    )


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


@router.post(BASE + "/{rule_id}/exclude", status_code=204)
def exclude(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    rule_id: ID,
    payload: s.RegexGrantObject,
    request: Request,
    admin: Editor,
) -> Response:
    require(admin, "owner", "operator")
    with mutation(request, admin) as session:
        rule = get_rule(session, subject_type, subject_id, rule_id)
        if exclude_automatic(
            session, (subject_type, subject_id, rule.app_id, rule.schema, payload.object_name)
        ):
            event(
                session,
                request,
                admin,
                "regex_rule.object_excluded",
                rule.id,
                object_name=payload.object_name,
            )
    return Response(status_code=204)


@router.post(BASE + "/{rule_id}/restore", status_code=202, response_model=s.RegexGrantRule)
def restore(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    rule_id: ID,
    payload: s.RegexGrantObject,
    request: Request,
    admin: Editor,
) -> s.RegexGrantRule:
    require(admin, "owner")
    with mutation(request, admin) as session:
        rule = get_rule(session, subject_type, subject_id, rule_id)
        check_scope(request, session, rule.app_id, rule.schema)
        if rule.active_pattern is None:
            raise ApiError(409, "regex_rule_inactive", "An active rule is required")
        found(
            session.get(
                RegexGrantExclusion,
                (subject_type, subject_id, rule.app_id, rule.schema, payload.object_name),
            )
        )
        queue(request, session, admin, rule, rule.active_pattern, payload.object_name)
        return serialize_rule(request, session, rule)
