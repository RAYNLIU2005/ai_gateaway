from uuid import uuid4

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import schemas as s
from ..errors import ApiError
from .models import ApprovedObject, ObjectGrant


def ensure_objects(session: Session, refs: list[s.ObjectRef]) -> None:
    pairs = {(ref.schema_name, ref.object_name) for ref in refs}
    if len(pairs) != len(refs):
        raise ApiError(422, "duplicate_object", "Object names must be unique in a grant batch")
    count = session.scalar(
        select(func.count())
        .select_from(ApprovedObject)
        .where(tuple_(ApprovedObject.schema, ApprovedObject.object_name).in_(pairs))
    )
    if count != len(pairs):
        raise ApiError(422, "unregistered_object", "An object is not in the reviewed registry")


def grant_objects(
    session: Session,
    *,
    subject_type: str,
    subject_id: str,
    scope: s.GrantScope,
    refs: list[s.ObjectRef],
    approval_id: str | None,
) -> list[str]:
    ensure_objects(session, refs)
    statement = (
        insert(ObjectGrant)
        .values(
            [
                {
                    "id": uuid4().hex,
                    "subject_type": subject_type,
                    "app_id": scope.app_id,
                    "tenant_key": scope.tenant_key,
                    "subject_id": subject_id,
                    "schema": ref.schema_name,
                    "object_name": ref.object_name,
                    "approval_id": approval_id,
                }
                for ref in refs
            ]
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
    return list(session.scalars(statement))
