from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..auth import Admin
from ..errors import ApiError
from ..models import Administrator
from .dependencies import services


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
