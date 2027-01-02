from typing import Annotated

from fastapi import APIRouter, Query, Request
from psycopg.errors import UniqueViolation
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from gateway.modules.authorization.infrastructure.orm import ObjectGrant, RegexGrantSource
from gateway.modules.execution.infrastructure.orm import SqlRequest
from gateway.modules.identity.infrastructure.orm import FeishuSubject, GroupParticipant

from .. import schemas as s
from ..errors import ApiError, found
from ..feishu.app_secret import open_app_secret
from ..feishu.contacts import FeishuContactClient
from .common import (
    Editor,
    Limit,
    Offset,
    SubjectID,
    User,
    event,
    list_page,
    management_session,
    mutation,
    require,
    services,
)

router = APIRouter(prefix="/feishu-subjects")
SubjectFilter = Annotated[str | None, Query(pattern=s.IDENTIFIER_PATTERN)]
SubjectSearch = Annotated[str, Query(max_length=128, pattern=r"^[^\x00]*$")]


@router.get("", response_model=s.Page[s.FeishuSubject])
def subjects(
    request: Request,
    _admin: User,
    subject_type: s.SubjectType | None = None,
    limit: Limit = 25,
    offset: Offset = 0,
    search: SubjectSearch = "",
    record_id: SubjectFilter = None,
):
    subject_grants = (
        ObjectGrant.subject_type == FeishuSubject.subject_type,
        ObjectGrant.subject_id == FeishuSubject.subject_id,
        ObjectGrant.revoked_at.is_(None),
    )
    grants = (
        select(func.count())
        .select_from(ObjectGrant)
        .where(*subject_grants)
        .correlate(FeishuSubject)
        .scalar_subquery()
    )
    last = (
        select(func.max(SqlRequest.created_at))
        .where(
            SqlRequest.token_id.is_not(None),
            (
                (FeishuSubject.subject_type == "group")
                & (SqlRequest.chat_type == "group")
                & (SqlRequest.chat_id == FeishuSubject.subject_id)
            )
            | (
                (FeishuSubject.subject_type == "person")
                & (SqlRequest.chat_type == "p2p")
                & (SqlRequest.sender_union_id == FeishuSubject.subject_id)
            ),
        )
        .correlate(FeishuSubject)
        .scalar_subquery()
    )
    query = select(
        FeishuSubject.__table__, grants.label("active_objects"), last.label("last_request_at")
    ).order_by(FeishuSubject.name, FeishuSubject.subject_type, FeishuSubject.subject_id)
    if subject_type is not None:
        query = query.where(FeishuSubject.subject_type == subject_type)
    if record_id is not None:
        manual = (
            select(func.count())
            .select_from(ObjectGrant)
            .where(*subject_grants, ObjectGrant.manual_source.is_(True))
            .correlate(FeishuSubject)
            .scalar_subquery()
        )
        regex = (
            select(func.count())
            .select_from(RegexGrantSource)
            .join(ObjectGrant, ObjectGrant.id == RegexGrantSource.grant_id)
            .where(*subject_grants)
            .correlate(FeishuSubject)
            .scalar_subquery()
        )
        query = query.add_columns((manual + regex).label("grant_sources")).where(
            FeishuSubject.subject_id == record_id
        )
    if term := search.strip():
        keyword = func.lower(term)
        query = query.where(
            or_(
                func.strpos(func.lower(FeishuSubject.name), keyword) > 0,
                func.strpos(func.lower(FeishuSubject.subject_id), keyword) > 0,
            )
        )
    return list_page(request, query, limit, offset)


@router.get("/person/{subject_id}/shared-access", response_model=s.SharedPersonalAccess)
def shared_access(subject_id: SubjectID, request: Request, _admin: User):
    sv = services(request)
    with sv.management.connection() as conn:
        rows = conn.execute(
            """
            SELECT i.union_id, i.app_id, i.open_id,
                   CASE WHEN i.disabled_at IS NOT NULL THEN 'disabled'
                        ELSE 'enabled' END AS status,
                   i.verified_at
            FROM feishu_user_mapping i
            WHERE EXISTS (
                SELECT 1 FROM feishu_user_mapping own
                WHERE own.union_id = i.union_id
                  AND (own.union_id = %s OR own.open_id = %s)
            )
            ORDER BY i.union_id, i.app_id, i.open_id
            """,
            (subject_id, subject_id),
        ).fetchall()
    return {"items": rows}


@router.post("", status_code=201, response_model=s.FeishuSubject)
def add_subject(payload: s.FeishuSubjectCreate, request: Request, admin: Editor):
    require(admin, "owner", "operator")
    row = FeishuSubject(**payload.model_dump())
    try:
        with mutation(request, admin) as session:
            session.add(row)
            event(
                session,
                request,
                admin,
                "feishu_subject.created",
                row.subject_id,
                subject_type=row.subject_type,
            )
    except IntegrityError as exc:
        if not isinstance(exc.orig, UniqueViolation):
            raise
        raise ApiError(409, "subject_exists", "The Feishu subject is already registered") from None
    return row


@router.patch("/{subject_type}/{subject_id}", response_model=s.FeishuSubject)
def patch_subject(
    subject_type: s.SubjectType,
    subject_id: SubjectID,
    payload: s.FeishuSubjectPatch,
    request: Request,
    admin: Editor,
):
    require(admin, "owner", "operator")
    with mutation(request, admin) as session:
        row = found(session.get(FeishuSubject, (subject_type, subject_id)))
        before = row.name
        row.name = payload.name
        event(
            session,
            request,
            admin,
            "feishu_subject.updated",
            subject_id,
            subject_type=subject_type,
            before={"name": before},
            after={"name": row.name},
        )
    return row


def name_source(
    session: Session, request: Request, subject_type: s.SubjectType, subject_id: str
) -> tuple[str, str, bytes]:
    sv = services(request)
    if subject_type == "person":
        source = """SELECT app_id, open_id AS lookup_id, verified_at AS observed_at
                    FROM feishu_user_mapping WHERE union_id=:subject AND disabled_at IS NULL"""
    else:
        source = """SELECT details->>'app_id' AS app_id, resource AS lookup_id,
                           created_at AS observed_at
                    FROM audit_events
                    WHERE action='feishu_subject.created' AND resource=:subject
                      AND details->>'subject_type'='group'"""
    rows = session.execute(
        text(f"""
            SELECT app.app_id, source.lookup_id, app.app_secret_ciphertext
            FROM ({source}) AS source JOIN gateway_apps app ON app.app_id=source.app_id
            WHERE app.status='enabled' AND app.source_id=:source_id AND app.tenant_key=:tenant
            ORDER BY source.observed_at DESC, app.app_id
        """),
        {
            "subject": subject_id,
            "source_id": sv.settings.source_id,
            "tenant": sv.settings.feishu_tenant_key,
        },
    )
    for row in rows:
        if row.app_secret_ciphertext is not None:
            return row.app_id, row.lookup_id, row.app_secret_ciphertext
    raise ApiError(
        409, "feishu_name_source_unavailable", "No connected Feishu app for this subject"
    )


@router.post("/{subject_type}/{subject_id}/refresh-name", response_model=s.FeishuSubject)
def refresh_name(
    subject_type: s.SubjectType, subject_id: SubjectID, request: Request, admin: Editor
):
    require(admin, "owner", "operator")
    key = (subject_type, subject_id)
    with management_session(request) as session:
        subject = found(session.get(FeishuSubject, key))
        previous = subject.name, subject.updated_at
        source = name_source(session, request, subject_type, subject_id)
    app_id, lookup_id, ciphertext = source
    sv = services(request)
    contact = FeishuContactClient(app_id, open_app_secret(sv.settings, app_id, ciphertext))
    if subject_type == "person":
        identity = contact.lookup(lookup_id, require_name=True)
        if identity.union_id != subject_id:
            raise ApiError(409, "mapping_identity_conflict", "Existing Feishu identity conflicts")
        name = identity.name
    else:
        name = contact.lookup_group(lookup_id).name
    with mutation(request, admin) as session:
        row = found(session.get(FeishuSubject, key))
        if (row.name, row.updated_at) != previous or name_source(
            session, request, subject_type, subject_id
        ) != source:
            raise ApiError(
                409, "feishu_name_refresh_conflict", "Subject or app changed during refresh"
            )
        if row.name != name:
            row.name = name
            event(
                session,
                request,
                admin,
                "feishu_subject.updated",
                subject_id,
                subject_type=subject_type,
                app_id=app_id,
                source="feishu",
                before={"name": previous[0]},
                after={"name": name},
            )
    return row


@router.get("/group/{chat_id}/participants", response_model=s.Page[s.GroupParticipant])
def group_participants(
    request: Request,
    admin: User,
    chat_id: SubjectID,
    app_id: SubjectFilter = None,
    limit: Limit = 25,
    offset: Offset = 0,
):
    require(admin, "owner", "auditor")
    query = select(GroupParticipant.__table__).where(GroupParticipant.chat_id == chat_id)
    if app_id:
        query = query.where(GroupParticipant.app_id == app_id)
    return list_page(
        request,
        query.order_by(
            GroupParticipant.last_seen_at.desc(), GroupParticipant.app_id, GroupParticipant.open_id
        ),
        limit,
        offset,
    )
