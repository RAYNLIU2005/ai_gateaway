"""Legacy imports. Add new behavior to the owning admin module."""

from .access import RECORD_READ_ROLES, require
from .audit import event
from .dependencies import (
    ID,
    Editor,
    EventID,
    Limit,
    Offset,
    RecordFilter,
    RequestFilter,
    SubjectID,
    User,
    services,
)
from .queries import list_page, registered_admin_name, registered_subject_name
from .sessions import management_session, mutation

__all__ = [
    "Editor",
    "EventID",
    "ID",
    "Limit",
    "Offset",
    "RECORD_READ_ROLES",
    "RecordFilter",
    "RequestFilter",
    "SubjectID",
    "User",
    "event",
    "list_page",
    "management_session",
    "mutation",
    "registered_admin_name",
    "registered_subject_name",
    "require",
    "services",
]
