from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    Field,
)

DashboardRange = Literal["today", "yesterday", "last_3_days", "last_7_days", "last_30_days"]
DashboardGranularity = Literal["hour", "day"]


class DashboardCounts(BaseModel):
    total: int
    succeeded: int = 0
    failed: int = 0
    denied: int = 0
    executing: int = 0
    timed_out: int = 0
    cancelled: int = 0


class DashboardBucket(BaseModel):
    start: datetime
    total: int


class DashboardObject(BaseModel):
    object_schema: str = Field(alias="schema")
    object_name: str
    request_count: int


class DashboardCategory(BaseModel):
    category: str
    total: int
    succeeded: int = 0
    failed: int = 0
    denied: int = 0
    executing: int = 0
    timed_out: int = 0
    cancelled: int = 0


class UsageRank(BaseModel):
    dimension: Literal["app", "group", "person", "sender"]
    key: str
    label: str | None
    total: int


class Dashboard(BaseModel):
    start: datetime
    end: datetime
    median_ms: float | None
    p95_ms: float | None
    usage: list[UsageRank]

    timezone: str
    granularity: DashboardGranularity
    counts: DashboardCounts
    pending_approvals: int
    trend: list[DashboardBucket]
    categories: list[DashboardCategory]
    objects: list[DashboardObject]
