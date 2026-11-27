from uuid import uuid4

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from .. import schemas as s
from ..errors import ApiError
from .common import found
from .grant_service import ensure_objects, grant_objects
from .models import Approval, FeishuSubject


def submit(session: Session, payload: s.ApprovalCreate, actor_id: str) -> Approval:
    ensure_objects(session, payload.objects)
    found(session.get(FeishuSubject, (payload.subject_type, payload.subject_id)))
    row = Approval(id=uuid4().hex, requested_by=actor_id, **payload.model_dump(by_alias=True))
    session.add(row)
    return row


def activate_grants(session: Session, approval: Approval) -> list[str]:
    return grant_objects(
        session,
        subject_type=approval.subject_type,
        subject_id=approval.subject_id,
        scope=s.GrantScope(app_id=approval.app_id, tenant_key=approval.tenant_key),
        refs=[s.ObjectRef.model_validate(ref) for ref in approval.objects],
        approval_id=approval.id,
    )


def decide(
    session: Session, entry_id: str, payload: s.DecisionCreate, actor_id: str
) -> tuple[Approval, list[str]]:
    original = found(session.get(Approval, entry_id, with_for_update=True))
    if original.oa_token_id is not None:
        raise ApiError(
            409,
            "oa_decision_required",
            "Only verified Feishu OA results can decide this application",
        )
    if original.requested_by == actor_id:
        raise ApiError(
            403, "self_approval_forbidden", "The requester cannot decide this application"
        )
    if original.status != "pending":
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
