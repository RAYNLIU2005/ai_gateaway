from uuid import uuid4

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import schemas as s
from ..errors import ApiError
from .common import found
from .models import Approval, ApprovedObject, ChatGroup, ObjectGrant


def ensure_objects(session: Session, refs: list[s.ObjectRef]) -> None:
    pairs = {(ref.schema_name, ref.object_name) for ref in refs}
    if len(pairs) != len(refs):
        raise ApiError(422, "duplicate_object", "Object names must be unique in an application")
    count = session.scalar(
        select(func.count())
        .select_from(ApprovedObject)
        .where(tuple_(ApprovedObject.schema, ApprovedObject.object_name).in_(pairs))
    )
    if count != len(pairs):
        raise ApiError(422, "unregistered_object", "An object is not in the reviewed registry")


def submit(session: Session, payload: s.ApprovalCreate, actor_id: str) -> Approval:
    ensure_objects(session, payload.objects)
    if payload.subject_type == "group":
        found(
            session.scalar(
                select(ChatGroup.id).where(
                    ChatGroup.app_id == payload.app_id,
                    ChatGroup.tenant_key == payload.tenant_key,
                    ChatGroup.chat_id == payload.subject_id,
                )
            )
        )
    row = Approval(id=uuid4().hex, requested_by=actor_id, **payload.model_dump(by_alias=True))
    session.add(row)
    return row


def activate_grants(session: Session, approval: Approval) -> list[str]:
    refs = [s.ObjectRef.model_validate(ref) for ref in approval.objects]
    ensure_objects(session, refs)
    grant_ids: list[str] = []
    for ref in refs:
        statement = (
            insert(ObjectGrant)
            .values(
                id=uuid4().hex,
                subject_type=approval.subject_type,
                app_id=approval.app_id,
                tenant_key=approval.tenant_key,
                subject_id=approval.subject_id,
                schema=ref.schema_name,
                object_name=ref.object_name,
                approval_id=approval.id,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    ObjectGrant.subject_type,
                    ObjectGrant.app_id,
                    ObjectGrant.tenant_key,
                    ObjectGrant.subject_id,
                    ObjectGrant.schema,
                    ObjectGrant.object_name,
                ],
                index_where=ObjectGrant.revoked_at.is_(None),
            )
            .returning(ObjectGrant.id)
        )
        grant_id = session.scalar(statement)
        if grant_id is not None:
            grant_ids.append(grant_id)
    return grant_ids


def decide(
    session: Session, entry_id: str, payload: s.DecisionCreate, actor_id: str
) -> tuple[Approval, list[str]]:
    original = found(session.get(Approval, entry_id, with_for_update=True))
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
