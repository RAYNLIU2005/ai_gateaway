"""Resolve the registered application's runtime scope in the management transaction."""

from typing import Any

from psycopg import Connection

from ..config import Settings
from ..errors import ApiError
from ..schemas import AppCapability, FeishuContext


def check_app(
    conn: Connection[dict[str, Any]],
    settings: Settings,
    ctx: FeishuContext,
    capability: AppCapability,
) -> None:
    row = conn.execute(
        "SELECT status, enabled_capabilities, source_id, tenant_key FROM gateway_apps WHERE app_id=%s",
        (ctx.app_id,),
    ).fetchone()
    if row is None:
        if settings.app_registry_required:
            raise ApiError(403, "app_not_registered", "Feishu application is not registered")
        return
    if row["source_id"] != settings.source_id or row["tenant_key"] != settings.feishu_tenant_key:
        raise ApiError(403, "source_scope_mismatch", "Application is outside the gateway scope")
    if row["status"] != "enabled":
        raise ApiError(403, "app_not_enabled", "Feishu application's queries are disabled")
    if capability not in row["enabled_capabilities"]:
        raise ApiError(
            403, "app_capability_disabled", "Application has not enabled this capability"
        )
