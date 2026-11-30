"""Feishu OA worker for immutable regex-rule requests, separate from object applications."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

import psycopg
from psycopg_pool import PoolTimeout, TooManyRequests
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .admin.grant_service import system_event
from .admin.models import FeishuSubject, RegexGrantExclusion, RegexGrantRequest, RegexGrantRule
from .db import Services
from .feishu_oa import FeishuOAClient
from .oa_approvals import TERMINAL, poll_instance
from .regex_grants import SCOPE_LOCK, RuleScope, refresh, scope_of

log = logging.getLogger("gateway.regex_oa")


def claim(sv: Services, app_id: str) -> RegexGrantRequest | None:
    config = sv.settings.regex_grant_oa
    if config is None:
        return None
    with Session(sv.management_engine, expire_on_commit=False) as session, session.begin():
        row = session.scalar(
            select(RegexGrantRequest)
            .where(
                RegexGrantRequest.status == "pending",
                RegexGrantRequest.app_id == app_id,
                RegexGrantRequest.tenant_key == sv.settings.feishu_tenant_key,
                RegexGrantRequest.oa_definition_code == config.approval_code,
                RegexGrantRequest.oa_applicant_open_id == config.applicant_open_id,
                RegexGrantRequest.oa_next_attempt_at <= func.now(),
            )
            .order_by(RegexGrantRequest.oa_next_attempt_at, RegexGrantRequest.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is not None:
            now: datetime = session.execute(select(func.now())).scalar_one()
            row.oa_next_attempt_at = now + timedelta(seconds=120)
            row.oa_attempt += 1
        return row


def apply_decision(session: Session, sv: Services, job: RegexGrantRequest) -> RuleScope | None:
    rule = session.get(RegexGrantRule, job.rule_id)
    if (
        rule is None
        or rule.generation != job.generation
        or rule.app_id != job.app_id
        or job.tenant_key != sv.settings.feishu_tenant_key
        or rule.schema not in sv.settings.regex_grant_schemas
        or session.get(FeishuSubject, (rule.subject_type, rule.subject_id)) is None
    ):
        return None
    if job.operation == "set_pattern":
        rule.approved_pattern = job.pattern
    else:
        if rule.active_pattern != job.pattern or job.object_name is None:
            return None
        excluded = session.scalar(
            delete(RegexGrantExclusion)
            .where(
                RegexGrantExclusion.subject_type == rule.subject_type,
                RegexGrantExclusion.subject_id == rule.subject_id,
                RegexGrantExclusion.app_id == rule.app_id,
                RegexGrantExclusion.schema == rule.schema,
                RegexGrantExclusion.object_name == job.object_name,
            )
            .returning(RegexGrantExclusion.object_name)
        )
        if excluded is None:
            return None
        session.execute(
            update(RegexGrantRule)
            .where(
                RegexGrantRule.subject_type == rule.subject_type,
                RegexGrantRule.subject_id == rule.subject_id,
                RegexGrantRule.app_id == rule.app_id,
                RegexGrantRule.schema == rule.schema,
            )
            .values(last_snapshot_at=None)
        )
    return scope_of(rule)


def store_outcome(
    sv: Services,
    job: RegexGrantRequest,
    instance: str | None,
    status: str | None,
    problem: str | None,
    poll_seconds: int,
) -> RuleScope | None:
    with Session(sv.management_engine) as session, session.begin():
        session.execute(SCOPE_LOCK)
        row = session.get(RegexGrantRequest, job.id, with_for_update=True)
        if row is None or row.status != "pending" or row.oa_attempt != job.oa_attempt:
            return None
        now: datetime = session.execute(select(func.now())).scalar_one()
        row.oa_next_attempt_at = now + timedelta(seconds=poll_seconds)
        if problem is not None:
            if row.oa_error != problem:
                system_event(
                    session,
                    "regex_rule.oa_sync_failed",
                    row.rule_id,
                    oa_request_id=row.id,
                    error=problem,
                )
            row.oa_error = problem
            return None
        row.oa_error = None
        if row.oa_instance_code is None and instance is not None:
            row.oa_instance_code = instance
            system_event(
                session,
                "regex_rule.oa_submitted",
                row.rule_id,
                oa_request_id=row.id,
                instance_code=instance,
            )
        if status is None or status not in TERMINAL:
            return None
        row.status = TERMINAL[status]
        scope = apply_decision(session, sv, row) if status == "APPROVED" else None
        if status == "APPROVED" and scope is None:
            row.status = "blocked"
            row.oa_error = "regex_scope_or_version_unavailable"
        row.decided_at = now
        row.oa_next_attempt_at = None
        system_event(
            session,
            f"regex_rule.oa_{row.status}",
            row.rule_id,
            oa_request_id=row.id,
            instance_code=instance,
            generation=row.generation,
            operation=row.operation,
        )
        return scope


def advance(sv: Services, client: FeishuOAClient) -> bool:
    job = claim(sv, client.settings.app_id)
    if job is None:
        return False
    instance, status, problem = poll_instance(client, job)
    scope = store_outcome(sv, job, instance, status, problem, client.settings.poll_seconds)
    if scope is not None:
        refresh(sv, scope)
    return True


async def run(sv: Services, stop: asyncio.Event) -> None:
    oa = sv.settings.feishu_oa
    if oa is None or sv.settings.regex_grant_oa is None:
        return
    client = FeishuOAClient(oa)
    while not stop.is_set():
        try:
            for _ in range(20):
                if stop.is_set() or not await run_in_threadpool(advance, sv, client):
                    break
        except (psycopg.Error, DBAPIError, PoolTimeout, TooManyRequests):
            log.warning("Regex rule OA synchronization could not update management storage")
        try:
            await asyncio.wait_for(stop.wait(), timeout=oa.poll_seconds)
        except TimeoutError:
            continue
