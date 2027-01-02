from __future__ import annotations

from typing import Annotated, cast

from fastapi import Depends, Path, Query, Request

from ..auth import Admin, current_admin, mutating_admin
from ..db import Services
from ..schemas import IDENTIFIER_PATTERN

User = Annotated[Admin, Depends(current_admin)]
Editor = Annotated[Admin, Depends(mutating_admin)]
ID = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
SubjectID = Annotated[str, Path(pattern=IDENTIFIER_PATTERN)]
EventID = Annotated[int, Path(gt=0, le=2**63 - 1)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100000)]
RecordFilter = Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")]
RequestFilter = RecordFilter


def services(request: Request) -> Services:
    return cast(Services, request.app.state.services)
