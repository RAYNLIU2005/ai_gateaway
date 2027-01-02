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
