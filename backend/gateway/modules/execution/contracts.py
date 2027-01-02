from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(slots=True)
class Admission:
    token_id: str
    statement: str = field(repr=False)
    metadata_scope: list[dict[str, str]] | None = field(repr=False)
    employee_id: str | None = None

    @property
    def actor(self) -> str:
        return f"enterprise:{self.employee_id}" if self.employee_id else f"agent:{self.token_id}"


class BoundQuery(Protocol):
    @property
    def parameters(self) -> list[Any]: ...


@dataclass(frozen=True)
class Statement:
    sql: str = field(repr=False)
    parameters: list[Any] = field(repr=False)
