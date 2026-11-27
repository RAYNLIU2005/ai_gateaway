from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Annotated, Any, Protocol, cast

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from gateway.audit import record
from gateway.config import Settings
from gateway.errors import ApiError
from gateway.identity import Directory

_SESSION_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
_NO_STORE = {"Cache-Control": "no-store"}


@dataclass(frozen=True, slots=True)
class Admin:
    id: str
    username: str
    role: str
    csrf_token: str = field(repr=False)


class _Services(Protocol):
    settings: Settings
    directory: Directory
    management: ConnectionPool[Connection[dict[str, Any]]]


class _Login(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[^\x00]+$")]
    password: Annotated[SecretStr, Field(min_length=1, max_length=1024)]


class _AuthRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def sanitized(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                # Validation errors may include rejected bodies or password values verbatim.
                raise ApiError(422, "invalid_request", "Invalid authentication request.") from None

        return sanitized


router = APIRouter(prefix="/api/admin/auth", route_class=_AuthRoute)


def _services(request: Request) -> _Services:
    return cast(_Services, request.app.state.services)


def _cookie_name(settings: Settings) -> str:
    return "__Host-admin_session" if settings.secure_cookie else "admin_session"


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _csrf_token(session_token: str) -> str:
    # Use a distinct hash domain; a stored session digest cannot be used to derive CSRF.
    return _token_hash("admin-csrf:" + session_token)


def _session_token(request: Request, settings: Settings) -> str | None:
    token = request.cookies.get(_cookie_name(settings))
    return token if token is not None and _SESSION_PATTERN.fullmatch(token) else None


def _require_token(request: Request, settings: Settings) -> str:
    token = _session_token(request, settings)
    if token is None:
        raise ApiError(401, "authentication_required", "A valid administrator session is required.")
    return token


def _check_origin(request: Request, settings: Settings) -> None:
    if request.headers.getlist("origin") != [settings.admin_origin]:
        raise ApiError(403, "invalid_origin", "The request origin is not allowed.")


def _admin(row: dict[str, Any], csrf: str) -> Admin:
    return Admin(id=row["id"], username=row["username"], role=row["role"], csrf_token=csrf)


def current_admin(request: Request) -> Admin:
    services = _services(request)
    token = _require_token(request, services.settings)
    csrf = _csrf_token(token)
    with services.management.connection() as conn:
        row = conn.execute(
            """
            SELECT a.id, a.username, a.role, s.csrf_token
            FROM admin_sessions AS s
            JOIN administrators AS a ON a.id = s.administrator_id
            WHERE s.token_hash = %s AND s.expires_at > now() AND a.enabled
            """,
            (_token_hash(token),),
        ).fetchone()
    if row is None or not hmac.compare_digest(row["csrf_token"], _token_hash(csrf)):
        raise ApiError(401, "authentication_required", "A valid administrator session is required.")
    admin = _admin(row, csrf)
    request.state.admin_id = admin.id
    return admin


def mutating_admin(request: Request) -> Admin:
    admin = current_admin(request)
    _check_origin(request, _services(request).settings)
    supplied = request.headers.getlist("x-csrf-token")
    if len(supplied) != 1 or not hmac.compare_digest(
        supplied[0].encode("utf-8"), admin.csrf_token.encode("ascii")
    ):
        raise ApiError(403, "invalid_csrf_token", "A valid CSRF token is required.")
    return admin


def _audit_login(
    conn: Connection[dict[str, Any]], request: Request, outcome: str, actor: str = "anonymous"
) -> None:
    record(
        conn,
        request_id=request.state.request_id,
        actor=actor,
        action="admin.login",
        resource="admin_auth",
        details={"outcome": outcome},
    )


def _consume_login_attempt(request: Request, services: _Services) -> bool:
    # Trust the ASGI peer, not headers supplied directly by the caller. Configure trusted proxies
    # at the ASGI server if deployed behind an ingress.
    host = request.client.host if request.client is not None else "unknown"
    bucket = hashlib.sha256(f"admin-login:{host}".encode()).hexdigest()
    with services.management.connection() as conn:
        allowed = conn.execute(
            """
            INSERT INTO login_rate_limits AS rate (bucket, count, expires_at)
            VALUES (%s, 1, date_trunc('minute', statement_timestamp()) + interval '1 minute')
            ON CONFLICT (bucket) DO UPDATE SET
                count = CASE WHEN rate.expires_at < EXCLUDED.expires_at THEN 1
                             ELSE rate.count + 1 END,
                expires_at = greatest(rate.expires_at, EXCLUDED.expires_at)
            WHERE rate.expires_at < EXCLUDED.expires_at OR rate.count < %s
            RETURNING count
            """,
            (bucket, services.settings.login_attempts_per_minute),
        ).fetchone()
        if allowed is None:
            _audit_login(conn, request, "rate_limited")
    return allowed is not None


def _invalid_login() -> ApiError:
    return ApiError(401, "invalid_credentials", "Administrator sign-in failed.")


@router.post("/login")
def login(payload: _Login, request: Request, response: Response) -> Admin:
    services = _services(request)
    settings = services.settings
    _check_origin(request, settings)
    if not _consume_login_attempt(request, services):
        raise ApiError(429, "rate_limited", "Too many administrator sign-in attempts.")
    try:
        user = services.directory.authenticate(
            payload.username, payload.password.get_secret_value()
        )
    except ApiError:
        with services.management.connection() as conn:
            _audit_login(conn, request, "directory_unavailable")
        raise
    if user is None:
        with services.management.connection() as conn:
            _audit_login(conn, request, "invalid_credentials")
        raise _invalid_login()

    token = secrets.token_urlsafe(32)
    csrf = _csrf_token(token)
    previous = _session_token(request, settings)
    with services.management.connection() as conn:
        # Take the administrator's row lock and recheck enabled in the session-issuing transaction.
        row = conn.execute(
            """
            UPDATE administrators SET username = %s, last_login_at = now()
            WHERE directory_id = %s AND entry_uuid = %s AND enabled
            RETURNING id, username, role
            """,
            (user.username, settings.ldap_directory_id, user.entry_uuid),
        ).fetchone()
        if row is None:
            _audit_login(conn, request, "not_authorized")
        else:
            if previous is not None:
                conn.execute(
                    "DELETE FROM admin_sessions WHERE token_hash = %s", (_token_hash(previous),)
                )
            conn.execute(
                """
                INSERT INTO admin_sessions (token_hash, administrator_id, csrf_token, expires_at)
                VALUES (%s, %s, %s, now() + %s * interval '1 second')
                """,
                (_token_hash(token), row["id"], _token_hash(csrf), settings.session_ttl_seconds),
            )
            _audit_login(conn, request, "success", actor=row["id"])
    if row is None:
        raise _invalid_login()

    response.headers.update(_NO_STORE)
    response.set_cookie(
        _cookie_name(settings),
        token,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="strict",
        path="/",
    )
    return _admin(row, csrf)


@router.get("/me")
def me(admin: Annotated[Admin, Depends(current_admin)], response: Response) -> Admin:
    response.headers.update(_NO_STORE)
    return admin


@router.post("/logout", status_code=204)
def logout(request: Request, admin: Annotated[Admin, Depends(mutating_admin)]) -> Response:
    services = _services(request)
    settings = services.settings
    token = _require_token(request, settings)
    with services.management.connection() as conn:
        conn.execute("DELETE FROM admin_sessions WHERE token_hash = %s", (_token_hash(token),))
        record(
            conn,
            request_id=request.state.request_id,
            actor=admin.id,
            action="admin.logout",
            resource="admin_auth",
        )
    response = Response(status_code=204, headers=_NO_STORE)
    response.delete_cookie(
        _cookie_name(settings),
        httponly=True,
        secure=settings.secure_cookie,
        samesite="strict",
        path="/",
    )
    return response
