from fastapi import APIRouter

from . import (
    administrators,
    app_categories,
    approvals,
    apps,
    catalog,
    dashboard,
    permissions,
    records,
    regex_rules,
    settings,
    subjects,
    tokens,
)

router = APIRouter(prefix="/api/admin", tags=["administration"])
router.include_router(administrators.router)
router.include_router(tokens.router)
router.include_router(apps.router)
router.include_router(app_categories.router)
router.include_router(subjects.router)
router.include_router(permissions.router)
router.include_router(regex_rules.router)
router.include_router(catalog.router)
router.include_router(approvals.router)
router.include_router(records.router)
router.include_router(dashboard.router)
router.include_router(settings.router)
