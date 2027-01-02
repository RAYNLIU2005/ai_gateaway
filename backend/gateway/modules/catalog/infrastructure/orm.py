from sqlalchemy.orm import Mapped, mapped_column

from gateway.persistence.base import Base


class ApprovedObject(Base):
    __tablename__ = "approved_objects"
    schema: Mapped[str] = mapped_column(primary_key=True)
    object_name: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str]
