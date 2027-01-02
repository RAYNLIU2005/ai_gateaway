from __future__ import annotations

import base64
import json
import math
from datetime import date, datetime, timedelta
from datetime import time as sql_time
from decimal import Decimal
from typing import Any
from uuid import UUID

from gateway.errors import ApiError


def json_cell(value: Any, depth: int = 0) -> Any:
    if depth > 32:
        raise ApiError(422, "unsupported_result", "Database value exceeds the serialization depth")
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (datetime, date, sql_time)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID, timedelta)):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, (tuple, list)):
        return [json_cell(element, depth + 1) for element in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: json_cell(element, depth + 1) for key, element in value.items()}
    raise ApiError(422, "unsupported_result", "Database value has an unsupported result type")


def json_size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
