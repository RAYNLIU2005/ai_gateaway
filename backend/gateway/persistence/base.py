"""Mappings of the existing gateway schema; SQL migrations own all DDL and ACLs."""

from datetime import datetime

from sqlalchemy import DateTime, FetchedValue
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class UpdatedRow:
    __mapper_args__ = {"eager_defaults": True}

    updated_at: Mapped[datetime | None] = mapped_column(
        server_default=FetchedValue(), server_onupdate=FetchedValue()
    )
