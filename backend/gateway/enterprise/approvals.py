"""Freeze routing and content before submission. Never use a Feishu ACL as an enterprise grant."""

import asyncio
import logging
import os
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from cryptography.fernet import InvalidToken
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ..approvals.oa_approvals import poll_instance
from ..approvals.service import build_named_form
from ..audit import record
from ..db import Services
from ..errors import ApiError
from ..feishu.oa import FeishuOAClient
from .identity import remote

log = logging.getLogger("gateway.enterprise.jobs")


@dataclass(frozen=True)
class Application:
    id: str
    oa_definition_code: str
    oa_applicant_open_id: str
    oa_instance_code: str | None
    oa_form: list[dict[str, Any]]


def submit(
    sv: Services, employee: str, schema: str, name: str, reason: str, key: UUID
) -> dict[str, Any]:
    config = sv.settings.feishu_oa
    template = os.getenv("GATEWAY_ENTERPRISE_TEMPLATE")
    if not config or not template or not reason.strip():
        raise ApiError(422, "application_unavailable", "Approval configuration or reason missing")
    source = sv.settings.source_id
    with sv.management.connection() as conn:
        user = conn.execute(
            "SELECT id,oa_identity FROM enterprise_users WHERE id=%s AND enabled AND directory_active FOR UPDATE",
            (employee,),
        ).fetchone()
        if not user or not user["oa_identity"]:
            raise ApiError(409, "mapping_required", "Verified OA mapping required")
        prior = conn.execute(
            "SELECT id,state,schema,object_name,reason FROM enterprise_applications WHERE submission_key=%s AND employee=%s",
            (key, employee),
        ).fetchone()
        if prior:
            if (prior["schema"], prior["object_name"], prior["reason"]) != (schema, name, reason):
                raise ApiError(409, "key_conflict", "Submission key already used")
            return dict(prior)
        item = conn.execute(
            """SELECT * FROM enterprise_visibility v WHERE source=%s AND schema=%s AND object_name=%s AND discoverable
          AND lower(left(schema,3))<>'pg_' AND lower(schema)<>'information_schema'
          AND NOT EXISTS (SELECT 1 FROM enterprise_access g WHERE g.employee=%s AND g.generation=v.generation) FOR SHARE""",
            (source, schema, name, employee),
        ).fetchone()
        if not item:
            raise ApiError(404, "unavailable", "Object unavailable")
        form = build_named_form(
            config,
            "person",
            "enterprise:" + employee,
            reason,
            [f"{source} / {schema}.{name} / {item['generation']}"],
        )
        row = conn.execute(
            """INSERT INTO enterprise_applications(employee,source,schema,object_name,generation,applicant,template,form,reason,submission_key)
         VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id,state""",
            (
                employee,
                source,
                schema,
                name,
                item["generation"],
                user["oa_identity"],
                template,
                Jsonb(form),
                reason,
                key,
            ),
        ).fetchone()
        if not row:
            raise ApiError(409, "application_exists", "Active application exists")
        record(
            conn,
            request_id=str(row["id"]),
            actor="employee:" + employee,
            action="enterprise.application.queued",
            resource=str(row["id"]),
        )
        return dict(row)


def advance(sv: Services, client: FeishuOAClient) -> bool:
    with sv.management.connection() as conn:
        row = conn.execute("""UPDATE enterprise_applications SET retry_at=clock_timestamp()+interval '60 seconds',attempts=attempts+1
          WHERE id=(SELECT id FROM enterprise_applications WHERE state IN ('queued','submitted','approved_pending_grant')
          AND retry_at<=now() AND attempts<10080 ORDER BY retry_at,id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""").fetchone()
    if not row:
        return False
    app = Application(row["id"].hex, row["template"], row["applicant"], row["oa_id"], row["form"])
    instance, status, problem = poll_instance(client, app)
    state = {
        "APPROVED": "approved_pending_grant",
        "REJECTED": "rejected",
        "CANCELED": "withdrawn",
        "DELETED": "withdrawn",
        "PENDING": "submitted",
        None: "submitted",
    }.get(status, "review")
    if problem:
        state = (
            "review" if problem == "oa_instance_mismatch" or row["attempts"] >= 10 else row["state"]
        )
    with sv.management.connection() as conn:
        updated = conn.execute(
            """UPDATE enterprise_applications SET state=%s,oa_id=coalesce(oa_id,%s),error_code=%s,
            attempts=CASE WHEN %s THEN attempts ELSE 0 END,retry_at=now()+interval '30 seconds',
            decided_at=CASE WHEN %s THEN coalesce(decided_at,now()) ELSE decided_at END
            WHERE id=%s AND attempts=%s AND state=%s AND retry_at=%s RETURNING id""",
            (
                state,
                instance,
                problem,
                bool(problem),
                status not in (None, "PENDING") and not problem,
                row["id"],
                row["attempts"],
                row["state"],
                row["retry_at"],
            ),
        ).fetchone()
        if not updated:
            return True
        if row["state"] != state or problem:
            record(
                conn,
                request_id=app.id,
                actor="system",
                action="enterprise.oa." + state,
                resource=app.id,
                details={"code": problem},
            )
    if state == "approved_pending_grant" and not problem and status == "APPROVED":
        activate(sv, app)
    return True


def activate(sv: Services, job: Application) -> None:
    with sv.management.connection() as conn:
        grant = conn.execute(
            """INSERT INTO enterprise_grants(employee,source,schema,object_name,generation,application,actor,reason)
          SELECT a.employee,a.source,a.schema,a.object_name,a.generation,a.id,'oa:'||a.oa_id,a.reason
          FROM enterprise_applications a JOIN enterprise_users u ON u.id=a.employee
          JOIN enterprise_visibility v USING(source,schema,object_name,generation)
          WHERE a.id=%s AND a.state='approved_pending_grant' AND a.oa_id IS NOT NULL
          AND a.source=%s AND u.enabled AND u.directory_active AND u.oa_identity=a.applicant
          AND a.applicant=%s AND a.template=%s AND a.form=%s AND v.discoverable
          FOR UPDATE OF a,u,v ON CONFLICT DO NOTHING RETURNING id""",
            (
                job.id,
                sv.settings.source_id,
                job.oa_applicant_open_id,
                job.oa_definition_code,
                Jsonb(job.oa_form),
            ),
        ).fetchone()
        if not grant:
            return
        conn.execute(
            "UPDATE enterprise_applications SET state='effective',effective_at=now() WHERE id=%s",
            (job.id,),
        )
        record(
            conn,
            request_id=job.id,
            actor="system",
            action="enterprise.grant.effective",
            resource=str(grant["id"]),
            details={"application": job.id},
        )


def compensate(sv: Services) -> bool:
    with sv.management.connection() as conn:
        row = conn.execute("""UPDATE enterprise_instances SET attempts=attempts+1,retry_at=now()+interval '1 minute'
             WHERE id=(SELECT id FROM enterprise_instances WHERE revoked_at IS NOT NULL
             AND compensated_at IS NULL AND retry_at<=now() AND attempts<10
             ORDER BY retry_at,id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""").fetchone()
    if not row:
        return False
    try:
        sid = sv.settings.sql_original_cipher.decrypt(row["external_ref"].encode()).decode()
        response = remote("REVOKE_URL", {"sid": sid, "client_id": row["client"]})
        if response.get("revoked") is not True:
            raise ApiError(503, "revoke_pending", "Revocation pending")
    except (ApiError, InvalidToken):
        log.warning("MCP grant revocation pending id=%s attempt=%s", row["id"], row["attempts"])
        return True
    with sv.management.connection() as conn:
        conn.execute(
            "UPDATE enterprise_instances SET compensated_at=now() WHERE id=%s", (row["id"],)
        )
        record(
            conn,
            request_id=None,
            actor="system",
            action="enterprise.revocation.confirmed",
            resource=str(row["id"]),
        )
    return True


async def run(sv: Services, stop: asyncio.Event) -> None:
    if not os.getenv("GATEWAY_ENTERPRISE_ISSUER"):
        return
    config = sv.settings.feishu_oa
    client = FeishuOAClient(config) if config and os.getenv("GATEWAY_ENTERPRISE_TEMPLATE") else None
    while not stop.is_set():
        try:
            for _ in range(10):
                if stop.is_set():
                    break
                revoke = await run_in_threadpool(compensate, sv)
                oa = await run_in_threadpool(advance, sv, client) if client else False
                if not revoke and not oa:
                    break
        except Exception as exc:
            log.error("Enterprise reconciliation unavailable type=%s", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=10)
        except TimeoutError:
            continue
