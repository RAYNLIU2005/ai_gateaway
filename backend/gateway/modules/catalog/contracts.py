"""A name is only unique within the configured source."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True, order=True)
class ResourceKey:
    source_id: str
    schema: str
    name: str

    @property
    def qualified_name(self) -> str:
        return f"{self.schema}.{self.name}"


@dataclass(frozen=True, slots=True)
class ResourceVersion:
    key: ResourceKey
    generation: UUID
