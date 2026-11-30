"""Materialize approved rules from the latest successful discovery snapshot."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from .admin.grant_service import detach_sources, eligible_objects, system_event
from .admin.models import ObjectGrant, RegexGrantExclusion, RegexGrantRule, RegexGrantSource
from .config import Settings
from .db import Services

SCOPE_LOCK = text("SELECT pg_advisory_xact_lock(740617092)")
BATCH_SIZE = 200


def rule_matches(session: Session, rule: RegexGrantRule, pattern: str) -> list[str]:
    excluded = set(
        session.scalars(
            select(RegexGrantExclusion.object_name).where(
                RegexGrantExclusion.subject_type == rule.subject_type,
                RegexGrantExclusion.subject_id == rule.subject_id,
                RegexGrantExclusion.app_id == rule.app_id,
                RegexGrantExclusion.schema == rule.schema,
            )
        )
    )
    return [
        name
        for name, _kind in eligible_objects(session, rule.schema, pattern)
        if name not in excluded
    ]


def accept_sources(
    session: Session, rule: RegexGrantRule, names: list[str], generation: int
) -> None:
    active = (
        ObjectGrant.subject_type == rule.subject_type,
        ObjectGrant.subject_id == rule.subject_id,
        ObjectGrant.app_id == rule.app_id,
        ObjectGrant.schema == rule.schema,
        ObjectGrant.revoked_at.is_(None),
    )
    present = dict(
        session.execute(
            select(ObjectGrant.object_name, ObjectGrant.id).where(
                *active, ObjectGrant.object_name.in_(names)
            )
        )
        .tuples()
        .all()
    )
    missing = set(names).difference(present)
    if missing:
        registered = session.execute(
            text("""SELECT name, gateway.register_catalog_object(:schema, name) AS kind
                    FROM unnest(CAST(:names AS text[])) AS name"""),
            {"schema": rule.schema, "names": sorted(missing)},
        )
        for row in registered:
            if row.kind is not None:
                system_event(
                    session,
                    "object.registered",
                    f"{rule.schema}.{row.name}",
                    kind=row.kind,
                    rule_id=rule.id,
                    generation=generation,
                )
        new = session.execute(
            text("""
            INSERT INTO gateway.object_grants (id, subject_type, subject_id, app_id, schema, object_name, manual_source)
            SELECT input.id, :subject_type, :subject_id, :app_id, a.schema, a.object_name, false
            FROM unnest(CAST(:names AS text[]), CAST(:ids AS text[])) AS input(name, id)
            JOIN gateway.approved_objects a ON a.schema=:schema AND a.object_name=input.name
            ON CONFLICT (subject_type, app_id, subject_id, schema, object_name) WHERE revoked_at IS NULL
            DO NOTHING RETURNING object_name, id
            """),
            {
                "subject_type": rule.subject_type,
                "subject_id": rule.subject_id,
                "app_id": rule.app_id,
                "schema": rule.schema,
                "names": sorted(missing),
                "ids": [uuid4().hex for _ in missing],
            },
        ).all()
        present.update((row.object_name, row.id) for row in new)
    if not present:
        return
    stmt = insert(RegexGrantSource).values(
        [
            {"rule_id": rule.id, "object_name": name, "grant_id": grant_id}
            for name, grant_id in present.items()
        ]
    )
    changed = session.execute(
        stmt.on_conflict_do_update(
            index_elements=[RegexGrantSource.rule_id, RegexGrantSource.object_name],
            set_={"grant_id": stmt.excluded.grant_id},
            where=RegexGrantSource.grant_id != stmt.excluded.grant_id,
        ).returning(RegexGrantSource.object_name, RegexGrantSource.grant_id)
    )
    for row in changed:
        system_event(
            session,
            "grant.regex_source_added",
            row.grant_id,
            rule_id=rule.id,
            generation=generation,
            subject_type=rule.subject_type,
            subject_id=rule.subject_id,
            app_id=rule.app_id,
            schema=rule.schema,
            object_name=row.object_name,
        )


RuleScope = tuple[str, str, str, str]


def scope_of(rule: RegexGrantRule) -> RuleScope:
    return (rule.subject_type, rule.subject_id, rule.app_id, rule.schema)


def scoped(scope: RuleScope | None):
    if scope is None:
        return ()
    kind, subject, app, schema = scope
    return (
        RegexGrantRule.subject_type == kind,
        RegexGrantRule.subject_id == subject,
        RegexGrantRule.app_id == app,
        RegexGrantRule.schema == schema,
    )


def attach_rule(session: Session, rule: RegexGrantRule, snapshot: datetime) -> list[str]:
    pattern = rule.approved_pattern or rule.active_pattern
    if pattern is None:
        return []
    generation = rule.generation if rule.approved_pattern is not None else rule.active_generation
    assert generation is not None
    names = rule_matches(session, rule, pattern)
    previous = set(
        session.scalars(
            select(RegexGrantSource.object_name).where(RegexGrantSource.rule_id == rule.id)
        )
    )
    for index in range(0, len(names), BATCH_SIZE):
        accept_sources(session, rule, names[index : index + BATCH_SIZE], generation)
    if rule.approved_pattern is not None:
        rule.active_pattern = rule.approved_pattern
        rule.active_generation = generation
        rule.approved_pattern = None
        system_event(session, "regex_rule.activated", rule.id, generation=generation)
    rule.last_snapshot_at = snapshot
    rule.last_sync_at = session.scalar(select(func.statement_timestamp()))
    rule.last_sync_error = None
    return sorted(previous.difference(names))


def reconcile(session: Session, settings: Settings, scope: RuleScope | None = None) -> None:
    session.execute(SCOPE_LOCK)
    rules = session.scalars(
        select(RegexGrantRule)
        .where(
            *scoped(scope),
            RegexGrantRule.active_pattern.is_not(None)
            | RegexGrantRule.approved_pattern.is_not(None),
        )
        .order_by(RegexGrantRule.id)
    ).all()
    if not rules:
        return
    snapshot = session.execute(
        text("""
          SELECT last_success_at,
                 last_success_at >= statement_timestamp() - make_interval(secs => :interval) AS fresh
          FROM gateway.catalog_sync_state JOIN gateway.catalog_settings USING (id)
          WHERE status='ok' AND last_success_at IS NOT NULL AND attempted_rules_revision=revision
        """),
        {"interval": settings.catalog_sync_interval_seconds},
    ).one_or_none()
    stale_by_rule: list[tuple[str, list[str]]] = []
    for rule in rules:
        if rule.schema not in settings.regex_grant_schemas:
            # An explicit schema scope restriction applies even during discovery outages.
            detach_sources(
                session, RegexGrantSource.rule_id == rule.id, reason="schema_not_allowed"
            )
            rule.last_snapshot_at = None
            rule.last_sync_error = None
            continue
        if snapshot is None or not snapshot.fresh:
            continue
        if rule.approved_pattern is None and rule.last_snapshot_at == snapshot.last_success_at:
            continue
        stale_by_rule.append((rule.id, attach_rule(session, rule, snapshot.last_success_at)))
    # A grant can move between two rule sources in one snapshot. Attach first so the
    # existing effective grant ID and history survive that handoff.
    for rule_id, stale in stale_by_rule:
        for index in range(0, len(stale), BATCH_SIZE):
            detach_sources(
                session,
                RegexGrantSource.rule_id == rule_id,
                RegexGrantSource.object_name.in_(stale[index : index + BATCH_SIZE]),
                reason="no_longer_matches_rule",
            )


def report_sync_failure(sv: Services, scope: RuleScope | None, started: datetime) -> None:
    with Session(sv.management_engine) as session, session.begin():
        session.execute(SCOPE_LOCK)
        session.execute(
            update(RegexGrantRule)
            .where(
                *scoped(scope),
                RegexGrantRule.active_pattern.is_not(None)
                | RegexGrantRule.approved_pattern.is_not(None),
                or_(RegexGrantRule.last_sync_at.is_(None), RegexGrantRule.last_sync_at <= started),
                RegexGrantRule.last_sync_error.is_distinct_from("regex_reconciliation_failed"),
            )
            .values(last_sync_error="regex_reconciliation_failed")
        )


def refresh(sv: Services, scope: RuleScope | None = None) -> None:
    started = None
    try:
        with Session(sv.management_engine) as session, session.begin():
            started = session.scalar(select(func.statement_timestamp()))
            reconcile(session, sv.settings, scope)
    except DBAPIError:
        # Diagnostic state describes a rolled-back attempt; it never changes authorization.
        if started is not None:
            report_sync_failure(sv, scope, started)
        raise
