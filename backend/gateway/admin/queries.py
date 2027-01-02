from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy import Select, func, select, text
from sqlalchemy.orm import InstrumentedAttribute

from ..models import Administrator, FeishuSubject
from .sessions import management_session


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
