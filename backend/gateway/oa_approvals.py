from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Depends, Request
from psycopg_pool import PoolTimeout, TooManyRequests
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from . import schemas as s
from .admin.approval_service import activate_grants
from .admin.common import ID, found, management_session, services
from .admin.grant_service import ensure_objects
from .admin.models import Approval, AuditEvent, FeishuSubject
from .config import FeishuOASettings
from .db import Services
from .errors import ApiError
from .execution import agent_bearer, lookup_agent_token, require_agent_scope, require_data_source
from .feishu_oa import INSTANCE_ID, FeishuError, FeishuOAClient

router = APIRouter(prefix="/api/agent/approvals", tags=["agent approvals"])
log = logging.getLogger("gateway.oa")
SUBJECT_LOCK = text("SELECT pg_advisory_xact_lock(740617092)")
OPEN_ID = re.compile(r"ou_[0-9a-fA-F]{32}\Z")
TERMINAL = {
    "APPROVED": "approved",
    "REJECTED": "rejected",
    "CANCELED": "canceled",
    "DELETED": "deleted",
}
AGENT_SECURITY = [Depends(agent_bearer)]
READ_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": s.ErrorResponse, "description": "Execution token is missing or invalid"},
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


def agent_token(request: Request) -> dict[str, Any]:
    with services(request).management.connection() as conn:
        token = lookup_agent_token(conn, request.headers.getlist("authorization"))
    if token is None:
        raise ApiError(401, "invalid_execution_token", "A valid execution token is required")
    return token


def build_form(
    config: FeishuOASettings,
    kind: str,
    subject_id: str,
    reason: str,
    objects: list[dict[str, str]],
) -> list[dict[str, Any]]:
    # The current template has no explicit subject widget. Do not let the applicant set it.
    return [
        {
            "id": config.reason_widget_id,
            "type": "textarea",
            "value": f"授权主体（{'群聊' if kind == 'group' else '个人'}）：{subject_id}\n申请原因：{reason}",
        },
        {
            "id": config.details_widget_id,
            "type": "fieldList",
            "value": [
                [
                    {
                        "id": config.object_widget_id,
                        "type": "input",
                        "value": f"{ref['schema']}.{ref['object_name']}",
                    }
                ]
                for ref in objects
            ],
        },
    ]


@router.post(
    "",
    status_code=202,
    response_model=s.AgentApproval,
    dependencies=AGENT_SECURITY,
    responses={
        **READ_ERRORS,
        403: {
            "model": s.ErrorResponse,
            "description": "Source scope or data source is not allowed",
        },
        409: {"model": s.ErrorResponse, "description": "Message already has a different request"},
    },
    description="Queue an object authorization request for a verified Feishu conversation. Does not grant permissions.",
)
def submit(request: Request, payload: s.AgentApprovalCreate) -> Approval:
    sv = services(request)
    token = agent_token(request)
    ctx = payload.feishu_context
    require_agent_scope(token, ctx)
    require_data_source(sv, payload.data_source_id)
    config = sv.settings.feishu_oa
    if config is None:
        raise ApiError(503, "oa_disabled", "Feishu OA is not configured")
    if (ctx.app_id, ctx.tenant_key) != (config.app_id, config.tenant_key):
        raise ApiError(403, "oa_scope_not_enabled", "Source is outside the Feishu OA scope")
    if OPEN_ID.fullmatch(ctx.sender_open_id) is None:
        raise ApiError(422, "invalid_oa_applicant", "An app-scoped Feishu open_id is required")
    kind, subject_id = ctx.subject()
    objects = [
        ref.model_dump(by_alias=True)
        for ref in sorted(payload.objects, key=lambda ref: (ref.schema_name, ref.object_name))
    ]
    with management_session(request) as session, session.begin():
        session.execute(SUBJECT_LOCK)
        existing = session.scalar(
            select(Approval).where(
                Approval.app_id == ctx.app_id,
                Approval.tenant_key == ctx.tenant_key,
                Approval.oa_message_id == ctx.message_id,
            )
        )
        if existing is not None:
            if (
                existing.oa_token_id != token["id"]
                or existing.oa_chat_id != ctx.chat_id
                or existing.oa_applicant_open_id != ctx.sender_open_id
                or (existing.subject_type, existing.subject_id) != (kind, subject_id)
                or existing.objects != objects
                or existing.reason != payload.reason
            ):
                raise ApiError(
                    409, "oa_message_conflict", "This Feishu message already has an application"
                )
            return existing
        ensure_objects(session, payload.objects)
        found(session.get(FeishuSubject, (kind, subject_id)))
        row = Approval(
            id=uuid4().hex,
            subject_type=kind,
            subject_id=subject_id,
            app_id=ctx.app_id,
            tenant_key=ctx.tenant_key,
            objects=objects,
            reason=payload.reason,
            oa_token_id=token["id"],
            oa_applicant_open_id=ctx.sender_open_id,
            oa_chat_id=ctx.chat_id,
            oa_message_id=ctx.message_id,
            oa_definition_code=config.approval_code,
            oa_status="queued",
            oa_form=build_form(config, kind, subject_id, payload.reason, objects),
            oa_next_attempt_at=func.now(),
        )
        session.add(row)
        audit(session, row, "oa.requested", request_id=request.state.request_id, subject_type=kind)
    return row


@router.get(
    "/{entry_id}",
    response_model=s.AgentApproval,
    dependencies=AGENT_SECURITY,
    responses=READ_ERRORS,
    description="Read an OA request submitted with this execution token.",
)
def get_status(entry_id: ID, request: Request) -> Approval:
    token = agent_token(request)
    with management_session(request) as session:
        return found(
            session.scalar(
                select(Approval).where(
                    Approval.id == entry_id,
                    Approval.oa_token_id == token["id"],
                    Approval.app_id == token["app_id"],
                    Approval.tenant_key == token["tenant_key"],
                )
            )
        )


def claim(sv: Services, config: FeishuOASettings) -> Approval | None:
    with Session(sv.management_engine, expire_on_commit=False) as session, session.begin():
        row = session.scalar(
            select(Approval)
            .where(
                Approval.app_id == config.app_id,
                Approval.tenant_key == config.tenant_key,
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


def verify_instance(row: Approval, data: dict[str, Any]) -> tuple[str, str]:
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


def advance(sv: Services, client: FeishuOAClient) -> bool:
    config = client.settings
    job = claim(sv, config)
    if job is None:
        return False
    instance, status, problem = job.oa_instance_code, None, None
    try:
        if not job.oa_definition_code or not job.oa_applicant_open_id or not job.oa_form:
            raise FeishuError("oa_invalid_application")
        xid = str(UUID(hex=job.id))
        if not instance:
            try:
                instance = client.create(
                    job.oa_definition_code, job.oa_applicant_open_id, xid, job.oa_form
                )
            except FeishuError as exc:
                if exc.code != "feishu_60012":
                    raise
                instance, status = verify_instance(job, client.get(xid))
        else:
            instance, status = verify_instance(job, client.get(instance))
    except FeishuError as exc:
        problem = exc.code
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
        if row is None or row.oa_attempt != job.oa_attempt or row.status != "pending":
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
