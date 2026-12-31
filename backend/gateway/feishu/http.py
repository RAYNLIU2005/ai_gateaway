"""HTTP transport for Feishu application APIs."""

from __future__ import annotations

import json
import re
from http.client import HTTPException
from time import monotonic
from typing import Any, cast
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from lark_oapi.api.approval.v4 import InstanceCreate
from lark_oapi.core import JSON

BASE = "https://open.feishu.cn/open-apis"
MAX_RESPONSE = 2**20


class FeishuError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class FeishuHTTPClient:
    def __init__(self, app_id: str, app_secret: str, error_prefix: str) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.error_prefix = error_prefix
        # Use SDK models with a transport constrained to Feishu; the SDK's synchronous
        # transport follows redirects and would also use ambient proxy settings.
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.token = ""
        self.token_until = 0.0

    def request(
        self,
        path: str,
        payload: dict[str, Any] | InstanceCreate | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        wire = JSON.marshal(payload)
        req = Request(BASE + path, wire.encode() if wire is not None else None, headers)
        try:
            response = self.opener.open(req, timeout=8)
        except HTTPError as exc:
            response = exc
        except (OSError, HTTPException, URLError):
            raise FeishuError(f"{self.error_prefix}_unreachable") from None
        try:
            with response:
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise FeishuError(f"{self.error_prefix}_invalid_response")
                body = json.loads(raw)
        except (OSError, HTTPException, ValueError, RecursionError):
            raise FeishuError(f"{self.error_prefix}_invalid_response") from None
        status = response.code
        code = body.get("code") if isinstance(body, dict) else None
        if type(code) is int and 0 < code < 10**9:
            if code in {99991663, 99991664, 99991668, 99991671, 99991677}:
                self.token_until = 0
            raise FeishuError(f"feishu_{code}")
        if status != 200 or type(code) is not int or code != 0:
            raise FeishuError(
                f"{self.error_prefix}_http_{status}"
                if status != 200
                else f"{self.error_prefix}_invalid_response"
            )
        return cast(dict[str, Any], body)

    def tenant_token(self) -> str:
        now = monotonic()
        if now >= self.token_until:
            data = self.request(
                "/auth/v3/tenant_access_token/internal",
                {"app_id": self.app_id, "app_secret": self.app_secret},
            )
            token, expires = data.get("tenant_access_token"), data.get("expire")
            if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,4096}", token):
                raise FeishuError(f"{self.error_prefix}_invalid_response")
            if type(expires) is not int or expires <= 0:
                raise FeishuError(f"{self.error_prefix}_invalid_response")
            self.token = token
            self.token_until = now + max(1, min(expires, 7200) - 60)
        return self.token
