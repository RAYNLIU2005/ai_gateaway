from __future__ import annotations

from typing import Any

from psycopg import Connection

from gateway.errors import ApiError
from gateway.modules.authorization.contracts import GrantSubject

Conn = Connection[dict[str, Any]]


def resolve_grants(
    conn: Conn, subject: GrantSubject, refs: frozenset[tuple[str, str]]
) -> list[str]:
    ids: list[str] = []
    for schema, name in sorted(refs):
        if subject.union_id is None:
            row = conn.execute(
                """
                SELECT g.id FROM object_grants g
                JOIN approved_objects o ON o.schema=g.schema AND o.object_name=g.object_name
                WHERE g.subject_type=%s AND g.subject_id=%s
                  AND g.schema=%s AND g.object_name=%s AND g.revoked_at IS NULL
                """,
                (subject.kind, subject.subject_id, schema, name),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT g.id FROM object_grants g
                JOIN feishu_user_mapping m
                  ON m.union_id=%s AND m.disabled_at IS NULL
                JOIN approved_objects o ON o.schema=g.schema AND o.object_name=g.object_name
                WHERE g.subject_type='person' AND g.subject_id IN (m.union_id, m.open_id)
                  AND g.schema=%s AND g.object_name=%s AND g.revoked_at IS NULL
                ORDER BY g.subject_id, g.id
                LIMIT 1
                """,
                (subject.union_id, schema, name),
            ).fetchone()
        if row is None:
            raise ApiError(
                403, "object_not_granted", "At least one referenced object is not authorized"
            )
        ids.append(row["id"])
    return ids


def effective_objects(conn: Conn, subject: GrantSubject) -> list[dict[str, Any]]:
    if subject.union_id is None:
        return conn.execute(
            """
            SELECT o.schema, o.object_name, o.kind FROM object_grants AS g
            JOIN approved_objects AS o ON o.schema = g.schema AND o.object_name = g.object_name
            WHERE g.subject_type=%s AND g.subject_id=%s
              AND g.revoked_at IS NULL
              AND lower(left(o.schema COLLATE pg_catalog."C", 3)) <> 'pg_'
              AND lower(o.schema COLLATE pg_catalog."C") <> 'information_schema'
            ORDER BY o.schema, o.object_name
            """,
            (subject.kind, subject.subject_id),
        ).fetchall()
    return conn.execute(
        """
        SELECT DISTINCT o.schema, o.object_name, o.kind FROM object_grants AS g
        JOIN feishu_user_mapping m
          ON m.union_id=%s AND m.disabled_at IS NULL
        JOIN approved_objects AS o ON o.schema = g.schema AND o.object_name = g.object_name
        WHERE g.subject_type='person' AND g.subject_id IN (m.union_id, m.open_id)
          AND g.revoked_at IS NULL
          AND lower(left(o.schema COLLATE pg_catalog."C", 3)) <> 'pg_'
          AND lower(o.schema COLLATE pg_catalog."C") <> 'information_schema'
        ORDER BY o.schema, o.object_name
        """,
        (subject.union_id,),
    ).fetchall()


def metadata_scope(conn: Conn, subject: GrantSubject) -> list[dict[str, str]]:
    return [
        {"table_schema": row["schema"], "table_name": row["object_name"]}
        for row in effective_objects(conn, subject)
    ]
