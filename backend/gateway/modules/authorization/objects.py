"""Resolve access only for the principal carried by this request, in the caller transaction."""

from dataclasses import replace

from gateway.errors import ApiError
from gateway.modules.authorization.contracts import GrantSubject
from gateway.modules.authorization.decision import (
    AccessRequest,
    Allowed,
    Denied,
    EmployeeAccess,
    decide,
)
from gateway.modules.authorization.infrastructure.grants import (
    Conn,
    agent_grants,
    agent_metadata,
    employee_grants,
)
from gateway.modules.authorization.infrastructure.grants import (
    effective_objects as effective_objects,
)
from gateway.modules.catalog.contracts import ResourceKey


def authorize(
    conn: Conn, request: AccessRequest, *, metadata: bool, metadata_enabled: bool = False
) -> Allowed | Denied:
    context = request.context
    if isinstance(context, EmployeeAccess):
        grants = employee_grants(conn, context.employee_id, request.source)
        decision = decide(request, grants, include_catalog=metadata)
        if isinstance(decision, Denied) or not metadata:
            return decision
        if not metadata_enabled or request.tool == "read_rows":
            return Denied(request, "metadata_disabled")
        return replace(decision, metadata_scope=tuple(grants))

    grants = agent_grants(conn, context.subject, request.resources)
    decision = decide(request, grants)
    if isinstance(decision, Denied) or not metadata:
        return decision
    return replace(decision, metadata_scope=agent_metadata(conn, context.subject, request.source))


# Legacy adapters for single-source callers.
def resolve_grants(
    conn: Conn, subject: GrantSubject, refs: frozenset[tuple[str, str]]
) -> list[str]:
    keys = frozenset(ResourceKey("", schema, name) for schema, name in refs)
    rows = agent_grants(conn, subject, keys)
    if len(rows) != len(keys):
        raise ApiError(
            403, "object_not_granted", "At least one referenced object is not authorized"
        )
    return [ids[0] for ids in rows.values()]


def metadata_scope(conn: Conn, subject: GrantSubject) -> list[dict[str, str]]:
    return [
        {"table_schema": row["schema"], "table_name": row["object_name"]}
        for row in effective_objects(conn, subject)
    ]
