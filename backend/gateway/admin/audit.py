from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy import insert
from sqlalchemy.orm import Session

from ..auth import Admin
from ..models import AuditEvent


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
