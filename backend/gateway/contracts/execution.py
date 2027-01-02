from __future__ import annotations

from typing import Annotated, Any

from pydantic import (
    Field,
    StringConstraints,
)

from .catalog import ApprovedObject
from .common import Input, Output, Scalar
from .identity import FeishuContext


class ErrorDetail(Output):
    code: str
    message: str
    request_id: str


class ErrorResponse(Output):
    error: ErrorDetail


class AuthorizedObjectsQuery(Input):
    feishu_context: FeishuContext


class AuthorizedObjectsResult(Output):
    request_id: str
    items: list[ApprovedObject]


class ExecutionCreate(Input):
    sql: Annotated[str, StringConstraints(min_length=1, max_length=16384, pattern=r"^[^\x00]*$")]
    parameters: Annotated[list[Scalar], Field(max_length=32)] = Field(default_factory=list)
    feishu_context: FeishuContext


class ExecutionResult(Output):
    request_id: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
