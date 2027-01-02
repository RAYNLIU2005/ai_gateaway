from dataclasses import dataclass

from gateway.errors import ApiError


@dataclass(frozen=True)
class Principal:
    employee: str
    authorization: str
    client: str
    account: str
    name: str
    department: str
    version: int


def reject() -> ApiError:
    return ApiError(401, "enterprise_auth_required", "Enterprise authentication required")
