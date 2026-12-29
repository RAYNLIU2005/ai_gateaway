from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, func, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import schemas as s
from ..errors import ApiError
from ..regex_matcher import object_matcher
from .models import (
    SUBJECT_EXCLUSION_SCOPE,
    ApprovedObject,
    AuditEvent,
    ObjectGrant,
    RegexGrantExclusion,
    RegexGrantRequest,
    RegexGrantRule,
    RegexGrantSource,
)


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


@dataclass(frozen=True)
class GrantChanges:
    created: list[str]
    attached: list[str]


def grant_objects(
    session: Session,
    *,
    subject_type: str,
    subject_id: str,
    refs: list[s.ObjectRef],
    approval_id: str | None,
) -> GrantChanges:
    ensure_objects(session, refs)
    attached = list(
        session.scalars(
            update(ObjectGrant)
            .where(
                ObjectGrant.subject_type == subject_type,
                ObjectGrant.subject_id == subject_id,
                ObjectGrant.revoked_at.is_(None),
                ObjectGrant.manual_source.is_(False),
                tuple_(ObjectGrant.schema, ObjectGrant.object_name).in_(
                    [(ref.schema_name, ref.object_name) for ref in refs]
                ),
            )
            .values(manual_source=True, approval_id=approval_id)
            .returning(ObjectGrant.id)
        )
    )
    statement = (
        insert(ObjectGrant)
        .values(
            [
                {
                    "id": uuid4().hex,
                    "subject_type": subject_type,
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
                ObjectGrant.subject_id,
                ObjectGrant.schema,
                ObjectGrant.object_name,
            ],
            index_where=ObjectGrant.revoked_at.is_(None),
        )
        .returning(ObjectGrant.id)
    )
    return GrantChanges(list(session.scalars(statement)), attached)


GrantKey = tuple[str, str, str, str]


def grant_key(grant: Any) -> GrantKey:
    return (grant.subject_type, grant.subject_id, grant.schema, grant.object_name)


def system_event(session: Session, action: str, resource: str, **details: Any) -> None:
    session.add(
        AuditEvent(actor="system:regex_grants", action=action, resource=resource, details=details)
    )


def detach_sources(session: Session, *conditions: Any, reason: str) -> None:
    rows = session.execute(
        delete(RegexGrantSource)
        .where(*conditions)
        .returning(
            RegexGrantSource.rule_id, RegexGrantSource.object_name, RegexGrantSource.grant_id
        )
    ).all()
    for row in rows:
        system_event(
            session,
            "grant.regex_source_removed",
            row.grant_id,
            rule_id=row.rule_id,
            object_name=row.object_name,
            reason=reason,
        )
    if not rows:
        return
    orphaned = session.execute(
        update(ObjectGrant)
        .where(
            ObjectGrant.id.in_({row.grant_id for row in rows}),
            ObjectGrant.manual_source.is_(False),
            ObjectGrant.revoked_at.is_(None),
            ~select(RegexGrantSource.grant_id)
            .where(RegexGrantSource.grant_id == ObjectGrant.id)
            .exists(),
        )
        .values(revoked_at=func.now())
        .returning(ObjectGrant.id)
    ).scalars()
    for grant_id in orphaned:
        system_event(session, "grant.revoked", grant_id, reason=reason)


def exclude_automatic(session: Session, key: GrantKey) -> bool:
    subject_type, subject_id, schema, object_name = key
    rules = select(RegexGrantRule.id).where(
        RegexGrantRule.subject_type == subject_type,
        RegexGrantRule.subject_id == subject_id,
        RegexGrantRule.schema == schema,
    )
    rule_apps = session.scalars(
        select(RegexGrantRule.app_id).where(
            RegexGrantRule.subject_type == subject_type,
            RegexGrantRule.subject_id == subject_id,
            RegexGrantRule.schema == schema,
        )
    ).all()
    created = False
    # A later subject-level rule must respect an explicit revoke even if no rule exists yet.
    for app_id in {app or SUBJECT_EXCLUSION_SCOPE for app in rule_apps} | {SUBJECT_EXCLUSION_SCOPE}:
        created = (
            session.scalar(
                insert(RegexGrantExclusion)
                .values(
                    subject_type=subject_type,
                    subject_id=subject_id,
                    app_id=app_id,
                    schema=schema,
                    object_name=object_name,
                )
                .on_conflict_do_nothing()
                .returning(RegexGrantExclusion.object_name)
            )
            is not None
        ) or created
    canceled = session.scalars(
        update(RegexGrantRequest)
        .where(
            RegexGrantRequest.rule_id.in_(rules),
            RegexGrantRequest.status == "pending",
            RegexGrantRequest.operation == "restore",
            RegexGrantRequest.object_name == object_name,
        )
        .values(status="canceled", decided_at=func.now(), oa_next_attempt_at=None)
        .returning(RegexGrantRequest.id)
    ).all()
    for request_id in canceled:
        system_event(session, "regex_rule.oa_canceled", request_id, reason="object_excluded")
    detach_sources(
        session,
        RegexGrantSource.rule_id.in_(rules),
        RegexGrantSource.object_name == object_name,
        reason="object_excluded",
    )
    return created or bool(canceled)


def eligible_objects(session: Session, schema: str, pattern: str) -> list[tuple[str, str]]:
    matches = object_matcher(pattern)
    rows = session.execute(
        text("""
          SELECT object_name, kind FROM direct_grant_catalog
          WHERE schema=:schema AND discovered AND direct_grant_state <> 'unsupported'
          ORDER BY object_name
        """),
        {"schema": schema},
    )
    return [(row.object_name, row.kind) for row in rows if matches(row.object_name)]
