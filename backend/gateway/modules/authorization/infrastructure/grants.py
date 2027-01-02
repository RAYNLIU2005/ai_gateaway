from __future__ import annotations

from typing import Any

from psycopg import Connection

from gateway.modules.authorization.contracts import GrantSubject
from gateway.modules.catalog.contracts import ResourceKey

Conn = Connection[dict[str, Any]]


def agent_grants(
    conn: Conn, subject: GrantSubject, refs: frozenset[ResourceKey]
) -> dict[ResourceKey, tuple[str, ...]]:
    grants: dict[ResourceKey, tuple[str, ...]] = {}
    for key in sorted(refs):
        schema, name = key.schema, key.name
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
            break
        grants[key] = (row["id"],)
    return grants


def employee_grants(conn: Conn, employee: str, source: str) -> dict[ResourceKey, tuple[str, ...]]:
    # The view enforces generation, validity and revocation in the admission transaction.
    rows = conn.execute(
        """
        SELECT schema,object_name,array_agg(id ORDER BY id) ids
        FROM enterprise_access WHERE employee=%s AND source=%s
        GROUP BY schema,object_name ORDER BY schema,object_name
        """,
        (employee, source),
    ).fetchall()
    return {
        ResourceKey(source, row["schema"], row["object_name"]): tuple(map(str, row["ids"]))
        for row in rows
    }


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


def agent_metadata(conn: Conn, subject: GrantSubject, source: str) -> tuple[ResourceKey, ...]:
    return tuple(
        ResourceKey(source, row["schema"], row["object_name"])
        for row in effective_objects(conn, subject)
    )
