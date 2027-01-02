"""Aggregate historical counts without depending on HTTP or current identities."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal


@dataclass(frozen=True, slots=True)
class UsageWindow:
    start: datetime
    end: datetime
    observed_until: datetime
    granularity: Literal["hour", "day"]

    @classmethod
    def for_range(cls, now: datetime, period: str) -> "UsageWindow":
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        days = {"today": 0, "yesterday": 1, "last_3_days": 2, "last_7_days": 6, "last_30_days": 29}
        start = today - timedelta(days=days[period])
        end = today if period == "yesterday" else today + timedelta(days=1)
        return cls(start, end, min(now, end), "hour" if period in ("today", "yesterday") else "day")

    def summarize(
        self, rows: Iterable[tuple[datetime, str, int]]
    ) -> tuple[dict[str, int], list[tuple[datetime, int]]]:
        counts = {"total": 0}
        buckets: dict[datetime, int] = {}
        for timestamp, status, total in rows:
            key = timestamp.replace(tzinfo=self.start.tzinfo)
            buckets[key] = buckets.get(key, 0) + total
            counts[status] = counts.get(status, 0) + total
            counts["total"] += total
        step = timedelta(hours=1) if self.granularity == "hour" else timedelta(days=1)
        trend = []
        bucket = self.start
        while bucket < self.end:
            trend.append((bucket, buckets.get(bucket, 0)))
            bucket += step
        return counts, trend
