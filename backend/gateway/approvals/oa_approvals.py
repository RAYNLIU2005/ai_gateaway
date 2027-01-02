from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Request
from psycopg_pool import PoolTimeout, TooManyRequests
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from gateway.modules.approvals.infrastructure.orm import Approval, RegexGrantRequest
from gateway.modules.audit.infrastructure.orm import AuditEvent
from gateway.modules.authorization.infrastructure.orm import RegexGrantRule
from gateway.modules.identity.infrastructure.orm import FeishuSubject

from .. import schemas as s
from ..admin import regex_rules
from ..admin.common import ID, management_session, services
from ..config import FeishuOASettings
from ..db import Services
from ..entrypoints.http.agent import agent_bearer
from ..errors import ApiError, found
from ..feishu.oa import INSTANCE_ID, FeishuError, FeishuOAClient
from ..modules.applications.agent_tokens import lookup_agent_token, require_agent_scope
from ..modules.identity.feishu_sync import sync_feishu_subject
from .service import activate_grants, oa_object_snapshot, queue_oa, require_oa_scope

router = APIRouter(prefix="/api/agent/approvals", tags=["agent approvals"])
log = logging.getLogger("gateway.oa")
SUBJECT_LOCK = text("SELECT pg_advisory_xact_lock(740617092)")
TERMINAL = {
    "APPROVED": "approved",
    "REJECTED": "rejected",
    "CANCELED": "canceled",
    "DELETED": "deleted",
}
AGENT_SECURITY = [Depends(agent_bearer)]
READ_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": s.ErrorResponse, "description": "Execution token is missing or invalid"},
    403: {"model": s.ErrorResponse, "description": "Source scope is not allowed"},
    404: {"model": s.ErrorResponse, "description": "Scoped record was not found"},
    422: {"model": s.ErrorResponse, "description": "Invalid request"},
    503: {"model": s.ErrorResponse, "description": "Management storage unavailable or OA disabled"},
}


def audit(
    session: Session,
    row: Approval,
    action: str,
    *,
    request_id: str | None = None,
    **details: Any,
) -> None:
    actor = f"agent:{row.oa_token_id}" if action == "oa.requested" else "system:feishu_oa"
    session.add(
        AuditEvent(
            request_id=request_id, actor=actor, action=action, resource=row.id, details=details
        )
    )


def agent_token(request: Request, *, app_id: str | None = None) -> dict[str, Any]:
    sv = services(request)
    with sv.management.connection() as conn:
        token = lookup_agent_token(conn, request.headers.getlist("authorization"))
    return require_agent_scope(token, app_id=app_id)


def regex_status(job: RegexGrantRequest, rule: RegexGrantRule) -> s.AgentRegexApproval:
    return s.AgentRegexApproval.model_validate(
        {
            "id": job.id,
            "rule_id": rule.id,
            "subject_type": rule.subject_type,
            "subject_id": rule.subject_id,
            "regex": {"schema": rule.schema, "pattern": job.pattern},
            "status": job.status if job.status in {"pending", "approved"} else "rejected",
            "oa_status": "queued"
            if job.status == "pending" and job.oa_instance_code is None
            else job.status,
            "oa_instance_code": job.oa_instance_code,
            "oa_error": job.oa_error,
        }
    )


def message_conflict() -> ApiError:
    return ApiError(409, "oa_message_conflict", "This Feishu message already has an application")


@router.post(
    "",
    status_code=202,
    response_model=s.AgentApproval | s.AgentRegexApproval,
    dependencies=AGENT_SECURITY,
    responses={
        **READ_ERRORS,
        403: {
            "model": s.ErrorResponse,
            "description": "Feishu application or OA scope is not allowed",
        },
        409: {"model": s.ErrorResponse, "description": "Message already has a different request"},
    },
    description="Queue either explicit objects or a regex rule for the verified Feishu conversation. Does not grant permissions.",
)
def submit(request: Request, payload: s.AgentApprovalCreate) -> Approval | s.AgentRegexApproval:
    sv = services(request)
    ctx = payload.feishu_context
    token = agent_token(request, app_id=ctx.app_id)
    sync_error = sync_feishu_subject(
        sv, request.state.request_id, request.headers.getlist("authorization"), ctx, None
    )
    if sync_error is not None:
        raise sync_error
    tenant_key = sv.settings.feishu_tenant_key
    config = require_oa_scope(sv.settings.feishu_oa, ctx.app_id)
    with management_session(request) as session, session.begin():
        session.execute(SUBJECT_LOCK)
        kind = "group" if ctx.chat_type == "group" else "person"
        if kind == "person":
            subject_id = session.execute(
                text(
                    "SELECT union_id FROM feishu_user_mapping "
                    "WHERE app_id=:app_id AND open_id=:open_id AND disabled_at IS NULL"
                ),
                {"app_id": ctx.app_id, "open_id": ctx.sender_open_id},
            ).scalar_one_or_none()
            subject_id = subject_id or ctx.sender_open_id
        else:
            subject_id = ctx.chat_id
        subject = found(session.get(FeishuSubject, (kind, subject_id)))
        applicant = ctx.sender_open_id
        existing = session.scalar(
            select(Approval).where(
                Approval.app_id == ctx.app_id,
                Approval.tenant_key == tenant_key,
                Approval.oa_message_id == ctx.message_id,
            )
        )
        regex_job = session.execute(
            select(RegexGrantRequest, RegexGrantRule)
            .join(RegexGrantRule, RegexGrantRule.id == RegexGrantRequest.rule_id)
            .where(
                RegexGrantRequest.app_id == ctx.app_id,
                RegexGrantRequest.tenant_key == tenant_key,
                RegexGrantRequest.oa_message_id == ctx.message_id,
            )
        ).one_or_none()
        scope = payload.regex
        if scope is not None:
            if existing is not None:
                raise message_conflict()
            if regex_job is not None:
                job, rule = regex_job
                applicant = ctx.sender_open_id
                if (
                    job.oa_token_id != token["id"]
                    or job.oa_chat_id != ctx.chat_id
                    or job.oa_applicant_open_id != applicant
                    or (rule.subject_type, rule.subject_id) != (kind, subject_id)
                    or (rule.schema, job.pattern, job.reason)
                    != (scope.schema_name, scope.pattern, payload.reason)
                ):
                    raise message_conflict()
                return regex_status(job, rule)
            regex_rules.validate_pattern(scope.pattern)
            regex_rules.check_scope(request, session, ctx.app_id, scope.schema_name)
            rule = regex_rules.new_rule(session, kind, subject_id, ctx.app_id, scope.schema_name)
            job = regex_rules.queue(
                request, session, rule, scope.pattern, payload.reason, agent=(token["id"], ctx)
            )
            return regex_status(job, rule)
        if regex_job is not None:
            raise message_conflict()
        assert payload.objects is not None
        objects = oa_object_snapshot(payload.objects)
        if existing is not None:
            applicant = ctx.sender_open_id
            if (
                existing.oa_token_id != token["id"]
                or existing.oa_chat_id != ctx.chat_id
                or existing.oa_applicant_open_id != applicant
                or (existing.subject_type, existing.subject_id) != (kind, subject_id)
                or existing.objects != objects
                or existing.reason != payload.reason
            ):
                raise message_conflict()
            return existing
        subject = found(session.get(FeishuSubject, (kind, subject_id)))
        row = queue_oa(
            session,
            config,
            tenant_key=tenant_key,
            subject=subject,
            refs=payload.objects,
            reason=payload.reason,
            applicant=applicant,
            token_id=token["id"],
            chat_id=ctx.chat_id,
            message_id=ctx.message_id,
        )
        audit(session, row, "oa.requested", request_id=request.state.request_id, subject_type=kind)
    return row


@router.get(
    "/{entry_id}",
    response_model=s.AgentApproval | s.AgentRegexApproval,
    dependencies=AGENT_SECURITY,
    responses=READ_ERRORS,
    description="Read an OA request submitted with this execution token.",
)
def get_status(entry_id: ID, request: Request) -> Approval | s.AgentRegexApproval:
    token = agent_token(request)
    tenant_key = services(request).settings.feishu_tenant_key
    with management_session(request) as session:
        row = session.scalar(
            select(Approval).where(
                Approval.id == entry_id,
                Approval.oa_token_id == token["id"],
                Approval.app_id == token["app_id"],
                Approval.tenant_key == tenant_key,
            )
        )
        if row is not None:
            return row
        job, rule = found(
            session.execute(
                select(RegexGrantRequest, RegexGrantRule)
                .join(RegexGrantRule, RegexGrantRule.id == RegexGrantRequest.rule_id)
                .where(
                    RegexGrantRequest.id == entry_id,
                    RegexGrantRequest.oa_token_id == token["id"],
                    RegexGrantRequest.app_id == token["app_id"],
                    RegexGrantRequest.tenant_key == tenant_key,
                )
            ).one_or_none()
        )
        return regex_status(job, rule)


def claim(sv: Services, config: FeishuOASettings) -> Approval | None:
    with Session(sv.management_engine, expire_on_commit=False) as session, session.begin():
        row = session.scalar(
            select(Approval)
            .where(
                Approval.app_id == config.app_id,
                Approval.tenant_key == sv.settings.feishu_tenant_key,
                Approval.oa_next_attempt_at <= func.now(),
            )
            .order_by(Approval.oa_next_attempt_at, Approval.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is not None:
            now: datetime = session.execute(select(func.now())).scalar_one()
            # Release the database connection before HTTP. Fence late workers using this version.
            row.oa_next_attempt_at = now + timedelta(seconds=120)
            row.oa_attempt += 1
        return row


def project_form(form: object) -> list[dict[str, Any]]:
    if not isinstance(form, list):
        raise FeishuError("oa_instance_mismatch")
    result: list[dict[str, Any]] = []
    for widget in form:
        if not isinstance(widget, dict):
            raise FeishuError("oa_instance_mismatch")
        kind = widget.get("type")
        value = widget.get("value")
        if kind == "fieldList":
            if not isinstance(value, list) or any(
                not isinstance(line, list)
                or any(not isinstance(cell, dict) or cell.get("type") != "input" for cell in line)
                for line in value
            ):
                raise FeishuError("oa_instance_mismatch")
            value = [project_form(line) for line in value]
        result.append({"id": widget.get("id"), "type": kind, "value": value})
    return result


class ApprovalInstance(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def oa_definition_code(self) -> str | None: ...

    @property
    def oa_applicant_open_id(self) -> str | None: ...

    @property
    def oa_instance_code(self) -> str | None: ...

    @property
    def oa_form(self) -> list[dict[str, Any]] | None: ...


def verify_instance(row: ApprovalInstance, data: dict[str, Any]) -> tuple[str, str]:
    instance = data.get("instance_code")
    status = data.get("status")
    uuid = data.get("uuid")
    definition = data.get("approval_code")
    reverted = data.get("reverted")
    if (
        not isinstance(instance, str)
        or INSTANCE_ID.fullmatch(instance) is None
        or row.oa_instance_code is not None
        and row.oa_instance_code.lower() != instance.lower()
        or not isinstance(uuid, str)
        or uuid.lower() != str(UUID(hex=row.id))
        or not isinstance(definition, str)
        or row.oa_definition_code is None
        or definition.lower() != row.oa_definition_code.lower()
        or data.get("open_id") != row.oa_applicant_open_id
        or not isinstance(status, str)
        or (reverted is not None and not isinstance(reverted, bool))
    ):
        raise FeishuError("oa_instance_mismatch")
    try:
        if project_form(json.loads(data["form"])) != row.oa_form:
            raise FeishuError("oa_instance_mismatch")
    except (TypeError, ValueError, KeyError, RecursionError):
        raise FeishuError("oa_instance_mismatch") from None
    if reverted is True or status == "REVERTED":
        return instance, "CANCELED"
    if status != "PENDING" and status not in TERMINAL:
        raise FeishuError("oa_unknown_status")
    return instance, status


def poll_instance(
    client: FeishuOAClient, job: ApprovalInstance
) -> tuple[str | None, str | None, str | None]:
    instance = job.oa_instance_code
    try:
        if not job.oa_definition_code or not job.oa_applicant_open_id or not job.oa_form:
            raise FeishuError("oa_invalid_application")
        xid = str(UUID(hex=job.id))
        if instance is not None:
            instance, status = verify_instance(job, client.get(instance))
            return instance, status, None
        try:
            return (
                client.create(job.oa_definition_code, job.oa_applicant_open_id, xid, job.oa_form),
                None,
                None,
            )
        except FeishuError as exc:
            if exc.code != "feishu_60012":
                raise
            instance, status = verify_instance(job, client.get(xid))
            return instance, status, None
    except FeishuError as exc:
        return instance, None, exc.code


def advance(sv: Services, client: FeishuOAClient) -> bool:
    config = client.settings
    job = claim(sv, config)
    if job is None:
        return False
    instance, status, problem = poll_instance(client, job)
    store_outcome(sv, job, instance, status, problem, config.poll_seconds)
    return True


def store_outcome(
    sv: Services,
    job: Approval,
    instance: str | None,
    status: str | None,
    problem: str | None,
    poll_seconds: int,
) -> None:
    with Session(sv.management_engine) as session, session.begin():
        # Align lock order with manual decisions and registry edits.
        if status in TERMINAL:
            session.execute(SUBJECT_LOCK)
        row = session.get(Approval, job.id, with_for_update=True)
        if (
            row is None
            or row.tenant_key != sv.settings.feishu_tenant_key
            or row.oa_attempt != job.oa_attempt
            or row.status != "pending"
        ):
            return
        now: datetime = session.execute(select(func.now())).scalar_one()
        row.oa_next_attempt_at = now + timedelta(seconds=poll_seconds)
        if problem is not None:
            if row.oa_error != problem:
                audit(session, row, "oa.sync_failed", error=problem)
            row.oa_error = problem
            return
        row.oa_error = None
        if row.oa_instance_code is None and instance is not None:
            row.oa_instance_code = instance
            row.oa_status = "pending"
            audit(session, row, "oa.submitted", instance_code=instance)
        if status is None or status not in TERMINAL:
            return
        row.oa_status = TERMINAL[status]
        row.oa_next_attempt_at = None
        row.decided_at = now
        grant_ids: list[str] = []
        if status == "APPROVED":
            try:
                if session.get(FeishuSubject, (row.subject_type, row.subject_id)) is None:
                    raise ApiError(
                        422, "unregistered_subject", "The subject is no longer registered"
                    )
                grant_ids = activate_grants(session, row)
            except ApiError as exc:
                row.oa_status = "blocked"
                row.oa_error = exc.code
        row.status = "approved" if row.oa_status == "approved" else "rejected"
        audit(session, row, f"oa.{row.oa_status}", instance_code=instance, grant_ids=grant_ids)


async def run(sv: Services, stop: asyncio.Event) -> None:
    config = sv.settings.feishu_oa
    if config is None:
        return
    client = FeishuOAClient(config)
    while not stop.is_set():
        try:
            for _ in range(20):
                if stop.is_set() or not await run_in_threadpool(advance, sv, client):
                    break
        except (psycopg.Error, DBAPIError, PoolTimeout, TooManyRequests):
            log.warning("Feishu OA synchronization could not update management storage")
        try:
            await asyncio.wait_for(stop.wait(), timeout=config.poll_seconds)
        except TimeoutError:
            continue
