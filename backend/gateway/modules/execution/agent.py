from __future__ import annotations

from typing import Any

from pglast import fingerprint

from gateway.db import Services
from gateway.errors import ApiError
from gateway.execution.app_registry import check_app
from gateway.execution.personal_access import grant_subject
from gateway.execution.sql_policy import SqlPolicyError, prepare_sql
from gateway.modules.applications.agent_tokens import lookup_agent_token, require_agent_scope
from gateway.modules.audit.agent import POLICY_VERSION, record_authorized_objects, write_admission
from gateway.modules.authorization.contracts import GrantSubject
from gateway.modules.authorization.decision import (
    MAX_REFERENCES,
    AccessRequest,
    Denied,
    FeishuAccess,
)
from gateway.modules.authorization.objects import authorize, effective_objects
from gateway.modules.catalog.contracts import ResourceKey
from gateway.modules.execution.contracts import Admission
from gateway.modules.identity.feishu_sync import sync_feishu_subject
from gateway.schemas import (
    ApprovedObject,
    AuthorizedObjectsQuery,
    AuthorizedObjectsResult,
    ExecutionCreate,
    FeishuContext,
)


def list_authorized_objects(
    sv: Services, rid: str, authorization: list[str], payload: AuthorizedObjectsQuery
) -> AuthorizedObjectsResult:
    ctx = payload.feishu_context
    mapping_error = sync_feishu_subject(sv, rid, authorization, ctx, "list_tables")
    error: ApiError | None = None
    items: list[ApprovedObject] = []
    subject: GrantSubject | None = None
    with sv.management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        token = lookup_agent_token(conn, authorization)
        trusted_context = None
        try:
            require_agent_scope(token, app_id=ctx.app_id)
            trusted_context = ctx
            check_app(conn, sv.settings, ctx, "list_tables")
            if mapping_error:
                raise mapping_error
            subject = grant_subject(conn, ctx)
            items = [ApprovedObject.model_validate(row) for row in effective_objects(conn, subject)]
        except ApiError as exc:
            error = exc
        record_authorized_objects(
            conn,
            rid,
            token["id"] if token else None,
            object_count=len(items),
            error_code=error.code if error else None,
            union_id=subject.union_id if subject else None,
            ctx=trusted_context,
            source=sv.settings.source_id,
        )
    if error:
        raise error
    return AuthorizedObjectsResult(request_id=rid, items=items)


def admit(sv: Services, rid: str, authorization: list[str], payload: ExecutionCreate) -> Admission:
    token: dict[str, Any] | None = None
    tenant_key = sv.settings.feishu_tenant_key
    trusted_context: FeishuContext | None = None
    subject: GrantSubject | None = None
    shape: str | None = None
    source: str | None = None
    grants: list[str] = []
    metadata_views: frozenset[str] = frozenset()
    decision = None
    error: ApiError | None = None
    statement: str | None = None
    mapping_error = sync_feishu_subject(sv, rid, authorization, payload.feishu_context, "query_sql")
    with sv.management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        token = lookup_agent_token(conn, authorization)
        try:
            ctx = payload.feishu_context
            verified = require_agent_scope(token, app_id=ctx.app_id)
            trusted_context = ctx
            source = sv.settings.source_id
            check_app(conn, sv.settings, ctx, "query_sql")
            if mapping_error:
                raise mapping_error
            try:
                prepared = prepare_sql(payload.sql, len(payload.parameters))
                if len(prepared.references) > MAX_REFERENCES:
                    raise SqlPolicyError("Too many referenced objects")
                shape = fingerprint(payload.sql)
                statement = prepared.statement
                metadata_views = prepared.metadata_views
            except (SqlPolicyError, ValueError, UnicodeError, RecursionError):
                raise ApiError(
                    422, "unsupported_sql", "SQL is outside the supported read-only subset"
                ) from None
            if metadata_views:
                check_app(conn, sv.settings, ctx, "metadata_read")
            subject = grant_subject(conn, ctx)
            context = FeishuAccess(
                verified["id"], tenant_key, ctx.app_id, ctx.sender_open_id, subject
            )
            refs = frozenset(
                ResourceKey(source, schema, name) for schema, name in prepared.references
            )
            request = AccessRequest(rid, context, source, "query_sql", POLICY_VERSION, refs)
            decision = authorize(conn, request, metadata=bool(metadata_views))
            if isinstance(decision, Denied):
                raise ApiError(
                    403, decision.reason, "At least one referenced object is not authorized"
                )
            grants = list(decision.grant_ids)
        except ApiError as exc:
            error = exc
        write_admission(
            conn,
            rid,
            token,
            trusted_context,
            tenant_key,
            source,
            shape,
            grants,
            metadata_views,
            error,
            subject,
        )
        if source is not None:
            ciphertext = sv.settings.sql_original_cipher.encrypt((rid + payload.sql).encode())
            conn.execute(
                "INSERT INTO sql_request_originals (request_id,ciphertext) VALUES (%s,%s)",
                (rid, ciphertext),
            )
    # The connection context above committed the decision and audit.
    if error:
        raise error
    assert token is not None and statement is not None
    assert decision is not None and not isinstance(decision, Denied)
    return Admission(decision, statement)
