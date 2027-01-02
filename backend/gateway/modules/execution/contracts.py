from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from gateway.modules.authorization.decision import Allowed
from gateway.modules.catalog.contracts import ResourceKey


@dataclass(frozen=True, slots=True)
class Admission:
    decision: Allowed
    statement: str = field(repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.decision, Allowed):
            raise TypeError("only allowed requests may execute")

    @property
    def metadata_scope(self) -> tuple[ResourceKey, ...] | None:
        return self.decision.metadata_scope

    @property
    def actor(self) -> str:
        return self.decision.request.context.actor


TerminalStatus = Literal["succeeded", "failed", "cancelled", "timed_out"]


@dataclass(frozen=True, slots=True)
class ExecutionOutcome:
    status: TerminalStatus
    code: str | None
    elapsed_ms: int
    row_count: int | None = None
    column_count: int | None = None
    truncated: bool | None = None

    def __post_init__(self) -> None:
        if (
            self.status not in ("succeeded", "failed", "cancelled", "timed_out")
            or self.elapsed_ms < 0
        ):
            raise ValueError("invalid completion")
        metrics = (self.row_count, self.column_count, self.truncated)
        if self.status == "succeeded":
            if self.code is not None or None in metrics:
                raise ValueError("success requires metrics and no error")
        elif not self.code or any(value is not None for value in metrics):
            raise ValueError("failure requires an error and no metrics")


class BoundQuery(Protocol):
    @property
    def parameters(self) -> list[Any]: ...


@dataclass(frozen=True)
class Statement:
    sql: str = field(repr=False)
    parameters: list[Any] = field(repr=False)
