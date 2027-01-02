from __future__ import annotations

from typing import Annotated

from pydantic import (
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

from .catalog import CatalogSettingsUpdate
from .common import Input, UpdatedRecord


class GlobalSettings(UpdatedRecord):
    catalog: CatalogSettingsUpdate
    options: dict[str, JsonValue]


class SettingsPatch(Input):
    catalog: CatalogSettingsUpdate | None = None
    options: dict[
        Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")], JsonValue
    ] = Field(default_factory=dict, max_length=100)

    @model_validator(mode="after")
    def validate_options(self) -> SettingsPatch:
        if not self.options and self.catalog is None:
            raise ValueError("No changes supplied")
        if "catalog" in self.options or "\\u0000" in self.model_dump_json():
            raise ValueError("Invalid option")
        return self
