from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, TypeVar, cast

from fastapi import Depends, Path, Query, Request
from sqlalchemy import Select, func, insert, select, text
from sqlalchemy.orm import InstrumentedAttribute, Session

from ..auth import Admin, current_admin, mutating_admin
from ..db import Services
from ..errors import ApiError
from ..schemas import IDENTIFIER_PATTERN
from .models import Administrator, AuditEvent, FeishuSubject

User = Annotated[Admin, Depends(current_admin)]
Editor = Annotated[Admin, Depends(mutating_admin)]
ID = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
SubjectID = Annotated[str, Path(pattern=IDENTIFIER_PATTERN)]
EventID = Annotated[int, Path(gt=0, le=2**63 - 1)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100000)]
RecordFilter = Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")]
RequestFilter = RecordFilter
RECORD_READ_ROLES = ("owner", "operator", "approver", "auditor")
T = TypeVar("T")


def services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


def require(admin: Admin, *roles: str) -> None:
    if admin.role not in roles:
        raise ApiError(403, "admin_permission_denied", "Insufficient administration permissions")


def management_session(request: Request) -> Session:
    return Session(services(request).management_engine, expire_on_commit=False)


@contextmanager
def mutation(request: Request, admin: Admin) -> Iterator[Session]:
    with management_session(request) as session, session.begin():
        # Serialize privileged mutations and recheck the role obtained at admission.
        session.execute(text("SELECT pg_advisory_xact_lock(740617092)"))
        role = session.scalar(
            select(Administrator.role).where(Administrator.id == admin.id, Administrator.enabled)
        )
        if role != admin.role:
            raise ApiError(403, "admin_permission_denied", "Administrator permissions changed")
        yield session


def event(
    session: Session,
    request: Request,
    admin: Admin,
    action: str,
    resource: str,
    *,
    related_request_id: str | None = None,
    **details: Any,
) -> int:
    session.flush()
    return session.execute(
        insert(AuditEvent)
        .values(
            request_id=related_request_id or request.state.request_id,
            actor=f"administrator:{admin.id}",
            action=action,
            resource=resource,
            details=details,
        )
        .returning(AuditEvent.id)
    ).scalar_one()


def found(row: T | None) -> T:
    if row is None:
        raise ApiError(404, "not_found", "Record not found")
    return row


def registered_admin_name(admin_id: InstrumentedAttribute[str | None]):
    return (
        select(Administrator.username)
        .where(Administrator.id == admin_id)
        .scalar_subquery()
        .label("requested_by_name")
    )


def registered_subject_name(
    subject_type: InstrumentedAttribute[str], subject_id: InstrumentedAttribute[str]
):
    return (
        select(FeishuSubject.name)
        .where(FeishuSubject.subject_type == subject_type, FeishuSubject.subject_id == subject_id)
        .scalar_subquery()
        .label("subject_name")
    )


def list_page(request: Request, query: Select[Any], limit: int, offset: int) -> dict[str, Any]:
    with management_session(request) as session:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        total = session.scalar(
            query.with_only_columns(func.count(), maintain_column_froms=True).order_by(None)
        )
        rows = session.execute(query.limit(limit).offset(offset)).mappings().all()
    return {"items": rows, "total": total, "limit": limit, "offset": offset}
