from fastapi import APIRouter, Request

from .. import schemas as s
from .common import RECORD_READ_ROLES, Limit, Offset, User, found, require, services

router = APIRouter(prefix="/object-catalog")


@router.get("", response_model=s.CatalogPage)
def objects(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    with services(request).management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        sync = found(
            conn.execute("""
            SELECT status, last_attempt_at, last_success_at FROM catalog_sync_state WHERE id=1
            """).fetchone()
        )
        count = found(conn.execute("SELECT count(*) AS total FROM object_catalog").fetchone())
        rows = conn.execute(
            """
            SELECT schema, object_name, kind, registered, discovered FROM object_catalog
            ORDER BY schema, object_name LIMIT %s OFFSET %s
            """,
            (limit, offset),
        ).fetchall()
    return {"items": rows, "total": count["total"], "limit": limit, "offset": offset, "sync": sync}
