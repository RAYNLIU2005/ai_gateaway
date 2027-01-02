from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    Field,
    StringConstraints,
)

from .common import Identifier, Input, Name, Output, UpdatedRecord

AppCapability = Literal["list_tables", "query_sql", "metadata_read"]
AppStatus = Literal["pending", "enabled", "disabled", "revoked"]
FeishuAppSecret = Annotated[
    str, StringConstraints(min_length=1, max_length=256, pattern=r"^[!-~]+$")
]


class GatewayAppCreate(Input):
    app_id: Annotated[str, StringConstraints(pattern=r"^cli_[A-Za-z0-9_-]{1,124}$")]
    display_name: Name
    category: Name = "未分类"


class GatewayAppUpdate(Input):
    app_secret: FeishuAppSecret | None = Field(
        default=None, repr=False, json_schema_extra={"writeOnly": True}
    )
    display_name: Name
    category: Name | None = None
    status: AppStatus
    enabled_capabilities: Annotated[list[AppCapability], Field(max_length=3)]


class GatewayAppRecord(Output):
    app_id: str
    display_name: str
    category: str
    source_id: str
    status: AppStatus
    enabled_capabilities: list[AppCapability]
    app_secret_configured: bool = False
    active_tokens: int = 0
    last_call_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class GatewayAppPermissionCheck(Input):
    """The check uses the registered application credentials and accepts no overrides."""


class AppCategoryCreate(Input):
    name: Name


class AppCategoryUpdate(Input):
    name: Name


class AppCategoryRecord(UpdatedRecord):
    name: str
    app_count: int
    created_at: datetime


class GatewayAppScope(Output):
    scope_name: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.:-]{1,200}$")]
    grant_status: Annotated[int, Field(strict=True, ge=1, le=2)]
    scope_type: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")] | None = None


class GatewayAppPermissions(Output):
    scopes: list[GatewayAppScope]


class TokenOptions(Input):
    name: Name
    expires_in_days: Annotated[int, Field(ge=1, le=730)]


class TokenCreate(TokenOptions):
    app_id: Identifier


class Token(UpdatedRecord):
    app_status: AppStatus | None = None
    id: str
    name: str
    app_id: str
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class ConnectionToken(Token):
    last_call_at: datetime | None


class IssuedToken(Token):
    token: str


class GatewayConnectionCreate(GatewayAppCreate):
    app_secret: FeishuAppSecret | None = Field(
        default=None, repr=False, json_schema_extra={"writeOnly": True}
    )
    enabled_capabilities: Annotated[list[AppCapability], Field(max_length=3)] = Field(
        default_factory=list
    )
    initial_token: TokenOptions | None = None


class GatewayConnectionCreated(GatewayAppRecord):
    initial_token: IssuedToken | None = None
