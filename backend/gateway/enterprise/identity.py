"""Use the configured authorization server's live, directory-backed introspection."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from ..audit import record
from ..db import Services
from ..errors import ApiError

router = APIRouter()
COOKIE = "__Host-enterprise"
FLOW = "__Host-oauth-flow"


def setting(key: str) -> str:
    value = os.getenv("GATEWAY_ENTERPRISE_" + key, "")
    if not value:
        raise ApiError(503, "enterprise_unconfigured", "Enterprise service unavailable")
    return value


def url(key: str) -> str:
    value = setting(key).rstrip("/")
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.fragment
        or parsed.query
    ):
        raise ApiError(503, "invalid_endpoint", "Invalid enterprise endpoint")
    return value


def resource() -> str:
    return url("ORIGIN") + "/mcp"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def reject() -> ApiError:
    return ApiError(401, "enterprise_auth_required", "Enterprise authentication required")


def remote(endpoint: str, fields: dict[str, str]) -> dict[str, Any]:
    try:
        with httpx.Client(
            timeout=4, trust_env=False, verify=os.getenv("GATEWAY_ENTERPRISE_CA") or True
        ) as client:
            response = client.post(
                url(endpoint), data=fields, auth=(setting("WEB_CLIENT"), setting("CLIENT_SECRET"))
            )
            response.raise_for_status()
            result = response.json()
            if isinstance(result, dict):
                return result
    except (httpx.HTTPError, ValueError, OSError):
        pass
    raise ApiError(503, "directory_unavailable", "Identity service unavailable")


@dataclass(frozen=True)
class Principal:
    employee: str
    authorization: str
    client: str
    account: str
    name: str
    department: str
    version: int


def validate(claims: dict[str, Any], web: bool) -> None:
    # sid must identify one grant, shared by all its refreshed access tokens.
    required = ("sub", "directory", "stable_id", "preferred_username", "name", "client_id", "sid")
    if any(
        not isinstance(claims.get(k), str) or not 0 < len(claims[k]) <= 256 or "\x00" in claims[k]
        for k in required
    ):
        raise reject()
    now = time.time()
    if (
        claims.get("active") is not True
        or claims.get("directory_active") is not True
        or claims.get("iss") != url("ISSUER")
        or claims.get("directory") != setting("DIRECTORY")
        or claims.get("aud") != (url("ORIGIN") + "/me" if web else resource())
        or type(claims.get("exp")) is not int
        or not now < claims["exp"] <= now + 86400
        or type(claims.get("auth_time")) is not int
        or claims["auth_time"] > now
        or type(claims.get("iat")) is not int
        or claims["iat"] > now
        or not isinstance(claims.get("scope"), str)
        or ("workspace" if web else "gateway.read") not in claims["scope"].split()
        or claims["client_id"]
        not in ([setting("WEB_CLIENT")] if web else setting("CLIENTS").split(","))
    ):
        raise reject()


def authenticate(sv: Services, token: str, web: bool = False) -> Principal:
    if not token or len(token) > 8192 or not token.isascii() or any(c.isspace() for c in token):
        raise reject()
    claims = remote("INTROSPECTION_URL", {"token": token})
    validate(claims, web)
    ref = digest(json.dumps([claims["iss"], claims["sid"]]))
    with sv.management.connection() as conn:
        user = conn.execute(
            """INSERT INTO enterprise_users(issuer,subject,directory,stable_id,account,display_name,department,directory_active)
          VALUES(%s,%s,%s,%s,%s,%s,%s,true)
          ON CONFLICT(issuer,subject) DO UPDATE SET account=excluded.account,display_name=excluded.display_name,
          department=excluded.department,verified_at=now()
          WHERE enterprise_users.directory=excluded.directory AND enterprise_users.stable_id=excluded.stable_id
          RETURNING id,enabled,directory_active,account,display_name,department,version,login_after<=to_timestamp(%s) as fresh""",
            (
                claims["iss"],
                claims["sub"],
                claims["directory"],
                claims["stable_id"],
                claims["preferred_username"],
                claims["name"],
                str(claims.get("department") or "未知")[:256],
                claims["auth_time"],
            ),
        ).fetchone()
        if not user or not user["enabled"] or not user["directory_active"]:
            raise ApiError(403, "employee_disabled", "Employee unavailable")
        instance = conn.execute(
            """INSERT INTO enterprise_instances(employee,client,session_ref,external_ref,web,expires_at)
           SELECT %s,%s,%s,%s,%s,to_timestamp(%s) WHERE %s
           ON CONFLICT(session_ref) DO UPDATE SET last_seen=now(),expires_at=excluded.expires_at
           WHERE enterprise_instances.revoked_at IS NULL AND enterprise_instances.employee=excluded.employee
             AND enterprise_instances.client=excluded.client AND enterprise_instances.web=excluded.web RETURNING id""",
            (
                user["id"],
                claims["client_id"],
                ref,
                sv.settings.sql_original_cipher.encrypt(claims["sid"].encode()).decode(),
                web,
                claims["exp"],
                user["fresh"],
            ),
        ).fetchone()
        if not instance:
            raise reject()
        return Principal(
            str(user["id"]),
            str(instance["id"]),
            claims["client_id"],
            user["account"],
            user["display_name"],
            user["department"],
            user["version"],
        )


def employee(request: Request) -> Principal:
    sv: Services = request.app.state.services
    if (
        request.headers.getlist("authorization")
        or len([k for k in request.cookies if k == COOKIE]) != 1
    ):
        raise reject()
    try:
        token = sv.settings.sql_original_cipher.decrypt(
            request.cookies[COOKIE].encode(), ttl=3600
        ).decode()
    except (ValueError, KeyError, UnicodeError, InvalidToken):
        raise reject() from None
    who = authenticate(sv, token, True)
    if request.method != "GET":
        if request.headers.getlist("origin") != [url("ORIGIN")] or request.headers.getlist(
            "x-csrf-token"
        ) != [digest("csrf:" + token)]:
            raise ApiError(403, "invalid_csrf", "Invalid request")
    request.state.enterprise_csrf = digest("csrf:" + token)
    return who


@router.get("/api/me/login")
def login(request: Request) -> RedirectResponse:
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    params = {
        "client_id": setting("WEB_CLIENT"),
        "response_type": "code",
        "scope": "workspace",
        "resource": url("ORIGIN") + "/me",
        "state": state,
        "redirect_uri": url("ORIGIN") + "/api/me/callback",
        "code_challenge_method": "S256",
        "code_challenge": challenge,
    }
    response = RedirectResponse(url("AUTH_URL") + "?" + urlencode(params), 303)
    cipher = request.app.state.services.settings.sql_original_cipher
    response.set_cookie(
        FLOW,
        cipher.encrypt((state + ":" + verifier).encode()).decode(),
        secure=True,
        httponly=True,
        samesite="lax",
        max_age=300,
    )
    return response


@router.get("/api/me/callback")
def callback(request: Request) -> RedirectResponse:
    sv: Services = request.app.state.services
    cipher = sv.settings.sql_original_cipher
    try:
        state, verifier = (
            cipher.decrypt(request.cookies[FLOW].encode(), ttl=300).decode().split(":")
        )
        params = request.query_params
        if (
            not hmac.compare_digest(state, params["state"])
            or params["iss"] != url("ISSUER")
            or any(len(params.getlist(k)) != 1 for k in ("state", "code", "iss"))
        ):
            raise reject()
        token = remote(
            "TOKEN_URL",
            {
                "grant_type": "authorization_code",
                "code": params["code"],
                "code_verifier": verifier,
                "redirect_uri": url("ORIGIN") + "/api/me/callback",
                "resource": url("ORIGIN") + "/me",
            },
        )["access_token"]
        if not isinstance(token, str):
            raise reject()
        who = authenticate(sv, token, True)
    except (KeyError, ValueError, InvalidToken, ApiError):
        with sv.management.connection() as conn:
            record(
                conn,
                request_id=request.state.request_id,
                actor="anonymous",
                action="enterprise.login.denied",
                resource="workspace",
            )
        raise reject() from None
    with sv.management.connection() as conn:
        record(
            conn,
            request_id=request.state.request_id,
            actor="enterprise:" + who.employee,
            action="enterprise.login",
            resource="workspace",
        )
    response = RedirectResponse("/me", 303)
    response.delete_cookie(FLOW, secure=True, httponly=True)
    response.set_cookie(
        COOKIE,
        cipher.encrypt(token.encode()).decode(),
        secure=True,
        httponly=True,
        samesite="lax",
        max_age=3600,
    )
    return response
