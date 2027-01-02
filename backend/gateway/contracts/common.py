from __future__ import annotations

from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from gateway.modules.authorization.contracts import SubjectType as SubjectType

Role = Literal["owner", "operator", "approver", "auditor"]

PermissionStatus = Literal["active", "revoked"]
PermissionSource = Literal["direct", "approval", "regex"]
ChatType = Literal["group", "p2p"]
IDENTIFIER_PATTERN = r"^[A-Za-z0-9_.:-]{1,128}$"
Identifier = Annotated[str, StringConstraints(pattern=IDENTIFIER_PATTERN)]
RecordId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
PgName = Annotated[str, StringConstraints(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]
RegexObjectPattern = Annotated[str, StringConstraints(min_length=1, max_length=256)]
OAReason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00]*$"),
]
Scalar = (
    Annotated[str, StringConstraints(max_length=8192, pattern=r"^[^\x00]*$")]
    | Annotated[int, Field(ge=-(2**63), le=2**63 - 1)]
    | float
    | bool
    | None
)


class Input(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", allow_inf_nan=False, str_max_length=32768
    )


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UpdatedRecord(Output):
    updated_at: datetime | None


T = TypeVar("T")


class Page(Output, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
