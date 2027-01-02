from dataclasses import dataclass
from typing import Literal

SubjectType = Literal["group", "person"]


@dataclass(frozen=True, slots=True)
class GrantSubject:
    kind: SubjectType
    app_id: str
    subject_id: str
    union_id: str | None = None

    def key(self) -> tuple[str, str]:
        return self.kind, self.subject_id


@dataclass(frozen=True, slots=True)
class GrantSources:
    manual: bool
    approval_id: str | None
    rule_ids: tuple[str, ...]

    @property
    def removable_direct(self) -> bool:
        # Removing a source must leave a regex grant and must never remove OA authority.
        return self.manual and not self.approval_id and bool(self.rule_ids)
