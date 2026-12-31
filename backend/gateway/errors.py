from __future__ import annotations

from typing import TypeVar

T = TypeVar("T")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


def found(row: T | None) -> T:
    if row is None:
        raise ApiError(404, "not_found", "Record not found")
    return row
