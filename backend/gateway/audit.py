from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb


def record(
    conn: Connection[dict[str, Any]],
    *,
    request_id: str | None,
    actor: str,
    action: str,
    resource: str,
    details: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_events (request_id, actor, action, resource, details)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (request_id, actor, action, resource, Jsonb(details if details is not None else {})),
    )
