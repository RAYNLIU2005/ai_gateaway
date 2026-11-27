"""Opt-in, same-origin Swagger UI for browsing the OpenAPI contract."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.openapi.docs import get_swagger_ui_html
from starlette.responses import FileResponse, HTMLResponse

from .errors import ApiError

ASSET_DIR = Path(__file__).resolve().parents[1] / "swagger" / "node_modules" / "swagger-ui-dist"
ASSETS = {
    "swagger-ui-bundle.js": "text/javascript",
    "swagger-ui.css": "text/css",
    "favicon-32x32.png": "image/png",
}


def require_enabled(request: Request) -> None:
    if not request.app.state.services.settings.swagger_ui_enabled:
        raise HTTPException(status_code=404)


router = APIRouter(prefix="/docs", dependencies=[Depends(require_enabled)], include_in_schema=False)


def check_asset(name: str) -> Path:
    path = ASSET_DIR / name
    if not path.is_file():
        raise ApiError(503, "swagger_assets_unavailable", "Swagger UI assets are unavailable")
    return path


@router.get("")
def swagger_page(request: Request) -> HTMLResponse:
    for name in ASSETS:
        check_asset(name)
    root = request.scope.get("root_path", "").rstrip("/")
    assets = f"{root}/docs/assets"
    return get_swagger_ui_html(
        openapi_url=f"{root}{request.app.openapi_url}",
        title=f"{request.app.title} - Swagger UI",
        swagger_js_url=f"{assets}/swagger-ui-bundle.js",
        swagger_css_url=f"{assets}/swagger-ui.css",
        swagger_favicon_url=f"{assets}/favicon-32x32.png",
        swagger_ui_parameters={
            "supportedSubmitMethods": [],
            "persistAuthorization": False,
            "validatorUrl": None,
            "queryConfigEnabled": False,
        },
    )


@router.get("/assets/{name}")
def swagger_asset(name: str) -> FileResponse:
    media_type = ASSETS.get(name)
    if media_type is None:
        raise HTTPException(status_code=404)
    return FileResponse(check_asset(name), media_type=media_type)
