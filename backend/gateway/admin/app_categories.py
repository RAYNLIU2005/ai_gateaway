"""Owner-managed application categories."""

from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .. import schemas as s
from ..errors import ApiError, found
from ..models import GatewayApp, GatewayAppCategory
from .access import require
from .audit import event
from .dependencies import Editor, Limit, Offset, User
from .queries import list_page
from .sessions import mutation

router = APIRouter(prefix="/app-categories")


def category_records():
    return (
        select(
            GatewayAppCategory.name,
            GatewayAppCategory.created_at,
            GatewayAppCategory.updated_at,
            func.count(GatewayApp.app_id).label("app_count"),
        )
        .outerjoin(GatewayApp, GatewayApp.category == GatewayAppCategory.name)
        .group_by(
            GatewayAppCategory.name,
            GatewayAppCategory.created_at,
            GatewayAppCategory.updated_at,
        )
        .order_by(GatewayAppCategory.name)
    )


def category_record(session, row: GatewayAppCategory) -> dict[str, object]:
    count = session.scalar(
        select(func.count(GatewayApp.app_id)).where(GatewayApp.category == row.name)
    )
    return {
        "name": row.name,
        "app_count": int(count or 0),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.get("", response_model=s.Page[s.AppCategoryRecord])
def categories(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    return list_page(request, category_records(), limit, offset)


@router.post("", status_code=201, response_model=s.AppCategoryRecord)
def create_category(payload: s.AppCategoryCreate, request: Request, admin: Editor):
    require(admin, "owner")
    row = GatewayAppCategory(name=payload.name, created_by=admin.id, updated_by=admin.id)
    try:
        with mutation(request, admin) as session:
            session.add(row)
            event(session, request, admin, "app_category.created", row.name)
    except IntegrityError:
        raise ApiError(
            409, "app_category_exists", "The application category already exists"
        ) from None
    return {
        "name": row.name,
        "app_count": 0,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.patch("/{category_name}", response_model=s.AppCategoryRecord)
def rename_category(
    category_name: s.Name, payload: s.AppCategoryUpdate, request: Request, admin: Editor
):
    require(admin, "owner")
    with mutation(request, admin) as session:
        row = found(session.get(GatewayAppCategory, category_name, with_for_update=True))
        if row.name == "未分类" and payload.name != row.name:
            raise ApiError(
                409,
                "app_category_default",
                "The default application category cannot be renamed",
            )
        if row.name != payload.name and session.get(GatewayAppCategory, payload.name) is not None:
            raise ApiError(409, "app_category_exists", "The application category already exists")
        previous = row.name
        row.name = payload.name
        row.updated_by = admin.id
        event(
            session,
            request,
            admin,
            "app_category.renamed",
            previous,
            before={"name": previous},
            after={"name": row.name},
        )
        session.flush()
        result = category_record(session, row)
    return result


@router.delete("/{category_name}", status_code=204)
def delete_category(category_name: s.Name, request: Request, admin: Editor) -> Response:
    require(admin, "owner")
    with mutation(request, admin) as session:
        row = found(session.get(GatewayAppCategory, category_name, with_for_update=True))
        if row.name == "未分类":
            raise ApiError(
                409,
                "app_category_default",
                "The default application category cannot be deleted",
            )
        app_count = session.scalar(
            select(func.count(GatewayApp.app_id)).where(GatewayApp.category == row.name)
        )
        if app_count:
            raise ApiError(
                409, "app_category_in_use", "Move applications before deleting this category"
            )
        session.delete(row)
        event(session, request, admin, "app_category.deleted", row.name)
    return Response(status_code=204)
