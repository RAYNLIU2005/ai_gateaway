from __future__ import annotations

from gateway.db import Services
from gateway.errors import ApiError
from gateway.execution.app_registry import check_app
from gateway.feishu.app_secret import open_app_secret
from gateway.feishu.contacts import (
    FeishuContactClient,
    mapped_union_id,
    observe_participant,
    register_group,
    register_mapping,
)
from gateway.modules.applications.agent_tokens import lookup_agent_token, require_agent_scope
from gateway.schemas import (
    AppCapability,
    FeishuContext,
)


def sync_feishu_subject(
    sv: Services,
    rid: str,
    authorization: list[str],
    ctx: FeishuContext,
    capability: AppCapability | None,
) -> ApiError | None:
    try:
        with sv.management.connection() as conn:
            token = lookup_agent_token(conn, authorization)
            if token is None or token["app_id"] != ctx.app_id:
                return None  # The admission path records the denial.
            credential = conn.execute(
                "SELECT app_secret_ciphertext FROM gateway_apps WHERE app_id=%s",
                (ctx.app_id,),
            ).fetchone()
            ciphertext = credential["app_secret_ciphertext"] if credential else None
            if capability is not None:
                check_app(conn, sv.settings, ctx, capability)
            refresh = ctx.chat_type == "group" and observe_participant(conn, ctx)
            if ciphertext is None:
                return None
            need_group = False
            if ctx.chat_type == "p2p":
                mapped = mapped_union_id(conn, ctx)
                if (
                    mapped is not None
                    and conn.execute(
                        "SELECT 1 FROM feishu_subjects WHERE subject_type='person' AND subject_id=%s",
                        (mapped,),
                    ).fetchone()
                ):
                    return None
            else:
                need_group = (
                    conn.execute(
                        "SELECT 1 FROM feishu_subjects WHERE subject_type='group' AND subject_id=%s",
                        (ctx.chat_id,),
                    ).fetchone()
                    is None
                )
                if not need_group and not refresh:
                    return None
        # Release the connection before making outbound HTTP requests.
        secret = open_app_secret(sv.settings, ctx.app_id, ciphertext)
        contact = FeishuContactClient(ctx.app_id, secret)
        identity = contact.lookup(ctx.sender_open_id) if ctx.chat_type == "p2p" else None
        group_identity = contact.lookup_group(ctx.chat_id) if need_group else None
        if refresh:
            try:
                identity = contact.lookup(ctx.sender_open_id)
            except ApiError:
                # An unavailable profile must not change group authorization.
                identity = None
        with sv.management.connection() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(740617092)")
            token = require_agent_scope(lookup_agent_token(conn, authorization), app_id=ctx.app_id)
            if capability is not None:
                check_app(conn, sv.settings, ctx, capability)
            current = conn.execute(
                "SELECT app_secret_ciphertext FROM gateway_apps WHERE app_id=%s",
                (ctx.app_id,),
            ).fetchone()
            if (current["app_secret_ciphertext"] if current else None) != ciphertext:
                raise ApiError(
                    503, "feishu_credentials_changed", "Retry after the credential update"
                )
            if ctx.chat_type == "p2p":
                assert identity is not None
                register_mapping(conn, ctx, identity, request_id=rid, token_id=token["id"])
            else:
                if group_identity is not None:
                    register_group(conn, ctx, group_identity, request_id=rid, token_id=token["id"])
                if refresh:
                    conn.execute(
                        """
                        UPDATE feishu_group_participants SET checked_at=now(),
                          name=coalesce(%s,name),union_id=coalesce(%s,union_id)
                        WHERE app_id=%s AND chat_id=%s AND open_id=%s
                    """,
                        (
                            identity.name if identity else None,
                            identity.union_id if identity else None,
                            ctx.app_id,
                            ctx.chat_id,
                            ctx.sender_open_id,
                        ),
                    )
    except ApiError as exc:
        return exc
    return None
