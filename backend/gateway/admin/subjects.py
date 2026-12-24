from typing import Annotated

from fastapi import APIRouter, Query, Request
from psycopg.errors import UniqueViolation
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from .. import schemas as s
from ..errors import ApiError
from .common import (
    Editor,
    Limit,
    Offset,
    SubjectID,
    User,
    event,
    found,
    list_page,
    mutation,
    require,
    services,
)
from .models import FeishuSubject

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
    query = select(FeishuSubject.__table__).order_by(
        FeishuSubject.name, FeishuSubject.subject_type, FeishuSubject.subject_id
    )
    if subject_type is not None:
        query = query.where(FeishuSubject.subject_type == subject_type)
    if record_id is not None:
        query = query.where(FeishuSubject.subject_id == record_id)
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
