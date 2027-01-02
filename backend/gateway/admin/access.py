from __future__ import annotations

from ..auth import Admin
from ..errors import ApiError

RECORD_READ_ROLES = ("owner", "operator", "approver", "auditor")


def require(admin: Admin, *roles: str) -> None:
    if admin.role not in roles:
        raise ApiError(403, "admin_permission_denied", "Insufficient administration permissions")
