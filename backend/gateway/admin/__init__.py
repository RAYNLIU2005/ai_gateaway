from fastapi import APIRouter

from . import administrators, approvals, groups, permissions, records, tokens

router = APIRouter(prefix="/api/admin", tags=["administration"])
router.include_router(administrators.router)
router.include_router(tokens.router)
router.include_router(groups.router)
router.include_router(permissions.router)
router.include_router(approvals.router)
router.include_router(records.router)
