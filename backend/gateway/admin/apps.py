"""Owner-managed Feishu application registry."""

from datetime import UTC, datetime

from fastapi import APIRouter, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from gateway.modules.applications.infrastructure.orm import (
    ExecutionToken,
    GatewayApp,
    GatewayAppCategory,
)
from gateway.modules.execution.infrastructure.orm import SqlRequest

from .. import schemas as s
from ..errors import ApiError, found
from ..feishu.app_secret import open_app_secret, seal_app_secret
from ..feishu.http import FeishuError, FeishuHTTPClient
from .common import (
    ID,
    Editor,
    Limit,
    Offset,
    RecordFilter,
    User,
    event,
    list_page,
    management_session,
    mutation,
    require,
    services,
)
from .tokens import delete_token_record, insert_token, revoke_app_token, token_page

router = APIRouter(prefix="/gateway-apps")


def app_records():
    active_tokens = (
        select(func.count())
        .where(
            ExecutionToken.app_id == GatewayApp.app_id,
            ExecutionToken.revoked_at.is_(None),
            ExecutionToken.expires_at > func.statement_timestamp(),
        )
        .correlate(GatewayApp)
        .scalar_subquery()
    )
    last_call = (
        select(func.max(SqlRequest.created_at))
        .where(SqlRequest.app_id == GatewayApp.app_id)
        .correlate(GatewayApp)
        .scalar_subquery()
    )
    return select(
        *(column for column in GatewayApp.__table__.c if column.key != "app_secret_ciphertext"),
        GatewayApp.app_secret_ciphertext.is_not(None).label("app_secret_configured"),
        active_tokens.label("active_tokens"),
        last_call.label("last_call_at"),
    )


@router.get("", response_model=s.Page[s.GatewayAppRecord])
def apps(
    request: Request,
    _admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    search: str | None = Query(None, max_length=128),
):
    query = app_records().order_by(GatewayApp.display_name, GatewayApp.app_id)
    if search:
        query = query.where(
            GatewayApp.display_name.icontains(search, autoescape=True)
            | GatewayApp.app_id.icontains(search, autoescape=True)
        )
    return list_page(request, query, limit, offset)


@router.get("/{app_id}", response_model=s.GatewayAppRecord)
def app_details(app_id: s.Identifier, request: Request, _admin: User):
    with management_session(request) as session:
        return found(
            session.execute(app_records().where(GatewayApp.app_id == app_id))
            .mappings()
            .one_or_none()
        )


@router.post("/{app_id}/check-permissions", response_model=s.GatewayAppPermissions)
def check_app_permissions(
    app_id: s.Identifier, _payload: s.GatewayAppPermissionCheck, request: Request, admin: Editor
):
    require(admin, "owner")
    settings = services(request).settings
    with management_session(request) as session:
        app = found(session.get(GatewayApp, app_id))
        if (app.tenant_key, app.source_id) != (settings.feishu_tenant_key, settings.source_id):
            raise ApiError(403, "source_scope_mismatch", "Application is outside the gateway scope")
        ciphertext = app.app_secret_ciphertext
    if ciphertext is None:
        raise ApiError(409, "feishu_credentials_missing", "No credentials for this Feishu app")
    secret = open_app_secret(settings, app_id, ciphertext)

    client = FeishuHTTPClient(app_id, secret, "app_permissions")
    try:
        token = client.tenant_token()
    except FeishuError as exc:
        if exc.code.startswith("feishu_"):
            raise ApiError(
                422, "feishu_credentials_rejected", "Feishu rejected the credentials"
            ) from None
        raise ApiError(
            503, "feishu_auth_unavailable", "Could not authenticate with Feishu"
        ) from None
    try:
        response = client.request("/application/v6/scopes", token=token)
        return s.GatewayAppPermissions.model_validate(response.get("data"))
    except (FeishuError, ValidationError) as exc:
        if isinstance(exc, FeishuError) and exc.code == "feishu_212100":
            raise ApiError(409, "feishu_app_not_installed", "Feishu app is not installed") from None
        raise ApiError(
            503, "feishu_permissions_unavailable", "Could not read Feishu scopes"
        ) from None


@router.get("/{app_id}/tokens", response_model=s.Page[s.ConnectionToken])
def app_tokens(
    app_id: s.Identifier,
    request: Request,
    _admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    record_id: RecordFilter = None,
):
    return token_page(request, limit, offset, record_id, app_id, include_usage=True)


@router.post("/{app_id}/tokens", status_code=201, response_model=s.IssuedToken)
def issue_app_token(app_id: s.Identifier, payload: s.TokenOptions, request: Request, admin: Editor):
    require(admin, "owner")
    with mutation(request, admin) as session:
        app = found(session.get(GatewayApp, app_id))
        return insert_token(session, request, admin, app_id, payload, app)


@router.delete("/{app_id}/tokens/{entry_id}", status_code=204)
def revoke_connection_token(
    app_id: s.Identifier, entry_id: ID, request: Request, admin: Editor
) -> Response:
    return revoke_app_token(entry_id, request, admin, app_id)


def record_app(
    session: Session, request: Request, admin: Editor, row: GatewayApp, action: str
) -> s.GatewayAppRecord:
    event(
        session,
        request,
        admin,
        action,
        row.app_id,
        category=row.category,
        status=row.status,
        capabilities=row.enabled_capabilities,
    )
    session.refresh(row)
    return s.GatewayAppRecord.model_validate(row).model_copy(
        update={"app_secret_configured": row.app_secret_ciphertext is not None}
    )


@router.post("", status_code=201, response_model=s.GatewayConnectionCreated)
def create_app(payload: s.GatewayConnectionCreate, request: Request, admin: Editor):
    require(admin, "owner")
    settings = services(request).settings
    ciphertext = (
        seal_app_secret(settings, payload.app_id, payload.app_secret)
        if payload.app_secret
        else None
    )
    with mutation(request, admin) as session:
        if session.get(GatewayApp, payload.app_id) is not None:
            raise ApiError(409, "app_exists", "Feishu application is already registered")
        if session.get(GatewayAppCategory, payload.category) is None:
            raise ApiError(422, "app_category_not_found", "Application category does not exist")
        row = GatewayApp(
            app_id=payload.app_id,
            display_name=payload.display_name,
            category=payload.category,
            tenant_key=settings.feishu_tenant_key,
            source_id=settings.source_id,
            status="enabled" if payload.enabled_capabilities else "pending",
            enabled_capabilities=sorted(set(payload.enabled_capabilities)),
            app_secret_ciphertext=ciphertext,
            created_by=admin.id,
            updated_by=admin.id,
        )
        session.add(row)
        record = record_app(session, request, admin, row, "app.registered")
        initial = payload.initial_token
        if initial is None and ciphertext is not None:
            initial = s.TokenOptions(name="初始执行令牌", expires_in_days=730)
        token = insert_token(session, request, admin, row.app_id, initial, row) if initial else None
        return s.GatewayConnectionCreated(
            **record.model_dump(exclude={"active_tokens"}),
            active_tokens=int(token is not None),
            initial_token=token,
        )


@router.patch("/{app_id}", response_model=s.GatewayAppRecord)
def update_app(app_id: s.Identifier, payload: s.GatewayAppUpdate, request: Request, admin: Editor):
    require(admin, "owner")
    if payload.status == "enabled" and not payload.enabled_capabilities:
        raise ApiError(422, "app_capability_required", "Select at least one query capability")
    ciphertext = (
        seal_app_secret(services(request).settings, app_id, payload.app_secret)
        if payload.app_secret
        else None
    )
    with mutation(request, admin) as session:
        row = found(session.get(GatewayApp, app_id, with_for_update=True))
        if row.status == "revoked":
            raise ApiError(409, "app_revoked", "Revoked applications cannot be modified")
        if ciphertext is not None:
            row.app_secret_ciphertext = ciphertext
            event(session, request, admin, "app.secret_updated", app_id)
        row.display_name = payload.display_name
        if payload.category is not None:
            if session.get(GatewayAppCategory, payload.category) is None:
                raise ApiError(422, "app_category_not_found", "Application category does not exist")
            row.category = payload.category
        row.status = payload.status
        row.enabled_capabilities = sorted(payload.enabled_capabilities)
        row.updated_by = admin.id
        row.updated_at = datetime.now(UTC)
        return record_app(session, request, admin, row, "app.updated")


@router.delete("/{app_id}/tokens/{entry_id}/record", status_code=204)
def delete_connection_token(
    app_id: s.Identifier, entry_id: ID, request: Request, admin: Editor
) -> Response:
    return delete_token_record(entry_id, app_id, request, admin)


@router.delete("/{app_id}", status_code=204)
def delete_app(app_id: s.Identifier, request: Request, admin: Editor) -> Response:
    require(admin, "owner")
    with mutation(request, admin) as session:
        app = found(session.get(GatewayApp, app_id, with_for_update=True))
        token_ids = session.scalars(
            update(ExecutionToken)
            .where(ExecutionToken.app_id == app_id, ExecutionToken.deleted_at.is_(None))
            .values(
                deleted_at=func.now(),
                revoked_at=func.coalesce(ExecutionToken.revoked_at, func.now()),
            )
            .returning(ExecutionToken.id)
        ).all()
        session.delete(app)
        event(session, request, admin, "app.deleted", app_id, token_ids=list(token_ids))
    return Response(status_code=204)
