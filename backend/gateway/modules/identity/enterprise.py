from gateway.errors import ApiError
from gateway.modules.identity.contracts import Principal as Principal


def reject() -> ApiError:
    return ApiError(401, "enterprise_auth_required", "Enterprise authentication required")
