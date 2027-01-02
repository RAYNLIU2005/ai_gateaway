import re
from typing import Any
from uuid import uuid4

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from gateway.modules.approvals.domain import ApprovalRequest, ManualDenial
from gateway.modules.approvals.infrastructure.orm import Approval
from gateway.modules.identity.infrastructure.orm import FeishuSubject

from .. import schemas as s
from ..config import FeishuOASettings
from ..errors import ApiError, found
from ..grants.service import ensure_objects, grant_objects

OPEN_ID = re.compile(r"ou_[0-9a-fA-F]{32}\Z")


def require_oa_scope(config: FeishuOASettings | None, app_id: str) -> FeishuOASettings:
    if config is None:
        raise ApiError(503, "oa_disabled", "Feishu OA is not configured")
    if app_id != config.app_id:
        raise ApiError(403, "oa_scope_not_enabled", "Source is outside the Feishu OA scope")
    return config


def oa_object_snapshot(refs: list[s.ObjectRef]) -> list[dict[str, str]]:
    return [
        ref.model_dump(by_alias=True)
        for ref in sorted(refs, key=lambda ref: (ref.schema_name, ref.object_name))
    ]


def build_form(
    config: FeishuOASettings, kind: str, subject_id: str, reason: str, objects: list[dict[str, str]]
) -> list[dict[str, Any]]:
    return build_named_form(
        config,
        kind,
        subject_id,
        reason,
        [f"{ref['schema']}.{ref['object_name']}" for ref in objects],
    )


def build_named_form(
    config: FeishuOASettings, kind: str, subject_id: str, reason: str, details: list[str]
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
                        "value": detail,
                    }
                ]
                for detail in details
            ],
        },
    ]


def queue_oa(
    session: Session,
    config: FeishuOASettings,
    *,
    tenant_key: str,
    subject: FeishuSubject,
    refs: list[s.ObjectRef],
    reason: str,
    applicant: str,
    requested_by: str | None = None,
    token_id: str | None = None,
    chat_id: str | None = None,
    message_id: str | None = None,
) -> Approval:
    if OPEN_ID.fullmatch(applicant) is None:
        raise ApiError(422, "invalid_oa_applicant", "An app-scoped Feishu open_id is required")
    ensure_objects(session, refs)
    objects = oa_object_snapshot(refs)
    row = Approval(
        id=uuid4().hex,
        subject_type=subject.subject_type,
        subject_id=subject.subject_id,
        app_id=config.app_id,
        tenant_key=tenant_key,
        objects=objects,
        reason=reason,
        requested_by=requested_by,
        oa_token_id=token_id,
        oa_applicant_open_id=applicant,
        oa_chat_id=chat_id,
        oa_message_id=message_id,
        oa_definition_code=config.approval_code,
        oa_status="queued",
        oa_form=build_form(config, subject.subject_type, subject.subject_id, reason, objects),
        oa_next_attempt_at=func.now(),
    )
    session.add(row)
    return row


def activate_grants(session: Session, approval: Approval) -> list[str]:
    changes = grant_objects(
        session,
        subject_type=approval.subject_type,
        subject_id=approval.subject_id,
        refs=[s.ObjectRef.model_validate(ref) for ref in approval.objects],
        approval_id=approval.id,
    )
    return changes.created + changes.attached


def approval_request(row: Approval) -> ApprovalRequest:
    return ApprovalRequest(
        row.tenant_key, row.requested_by, row.status, row.oa_status, row.oa_attempt
    )


def decide(
    session: Session, entry_id: str, payload: s.DecisionCreate, actor_id: str, tenant_key: str
) -> tuple[Approval, list[str]]:
    original = found(session.get(Approval, entry_id, with_for_update=True))
    denial = approval_request(original).manual_denial(tenant_key, actor_id)
    if denial is ManualDenial.TENANT:
        raise ApiError(403, "oa_scope_not_enabled", "Application is outside the configured tenant")
    if denial is ManualDenial.OA:
        raise ApiError(
            409,
            "oa_decision_required",
            "Only verified Feishu OA results can decide this application",
        )
    if denial is ManualDenial.SELF:
        raise ApiError(
            403, "self_approval_forbidden", "The requester cannot decide this application"
        )
    if denial is ManualDenial.CLOSED:
        raise ApiError(409, "already_decided", "The application has already been decided")
    grant_ids = activate_grants(session, original) if payload.decision == "approved" else []
    row = session.scalars(
        update(Approval)
        .where(Approval.id == entry_id)
        .values(
            status=payload.decision,
            decided_by=actor_id,
            decision_reason=payload.reason,
            decided_at=func.now(),
        )
        .returning(Approval),
        execution_options={"populate_existing": True},
    ).one()
    return row, grant_ids
