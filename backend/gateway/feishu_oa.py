from __future__ import annotations

import json
import re
from http.client import HTTPException
from time import monotonic
from typing import Any, cast
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from lark_oapi.api.approval.v4 import CreateInstanceResponse, GetInstanceResponse, InstanceCreate
from lark_oapi.core import JSON

from .config import FeishuOASettings

BASE = "https://open.feishu.cn/open-apis"
INSTANCE_ID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}\Z")
MAX_RESPONSE = 2**20


class FeishuError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class FeishuOAClient:
    def __init__(self, settings: FeishuOASettings) -> None:
        self.settings = settings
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
            raise FeishuError("oa_unreachable") from None
        try:
            with response:
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise FeishuError("oa_invalid_response")
                body = json.loads(raw)
        except (OSError, HTTPException, ValueError, RecursionError):
            raise FeishuError("oa_invalid_response") from None
        status = response.code
        code = body.get("code") if isinstance(body, dict) else None
        if type(code) is int and 0 < code < 10**9:
            if code in {99991663, 99991664, 99991668, 99991671, 99991677}:
                self.token_until = 0
            raise FeishuError(f"feishu_{code}")
        if status != 200 or type(code) is not int or code != 0:
            raise FeishuError(f"oa_http_{status}" if status != 200 else "oa_invalid_response")
        return cast(dict[str, Any], body)

    def tenant_token(self) -> str:
        now = monotonic()
        if now >= self.token_until:
            data = self.request(
                "/auth/v3/tenant_access_token/internal",
                {"app_id": self.settings.app_id, "app_secret": self.settings.app_secret},
            )
            token, expires = data.get("tenant_access_token"), data.get("expire")
            if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,4096}", token):
                raise FeishuError("oa_invalid_response")
            if type(expires) is not int or expires <= 0:
                raise FeishuError("oa_invalid_response")
            self.token = token
            self.token_until = now + max(1, min(expires, 7200) - 60)
        return self.token

    def create(self, definition: str, applicant: str, uuid: str, form: list[dict[str, Any]]) -> str:
        body = (
            InstanceCreate.builder()
            .approval_code(definition)
            .open_id(applicant)
            .uuid(uuid)
            .form(json.dumps(form, ensure_ascii=False, separators=(",", ":")))
            .build()
        )
        response = self.request("/approval/v4/instances", body, self.tenant_token())
        raw = response.get("data")
        if not isinstance(raw, dict):
            raise FeishuError("oa_invalid_response")
        try:
            data = CreateInstanceResponse(
                {"code": 0, "data": {"instance_code": raw.get("instance_code")}}
            ).data
            instance = data.instance_code if data is not None else None
        except (TypeError, ValueError, AttributeError, RecursionError):
            raise FeishuError("oa_invalid_response") from None
        if not isinstance(instance, str) or INSTANCE_ID.fullmatch(instance) is None:
            raise FeishuError("oa_invalid_response")
        return instance

    def get(self, instance_or_uuid: str) -> dict[str, Any]:
        if INSTANCE_ID.fullmatch(instance_or_uuid) is None:
            raise FeishuError("oa_invalid_response")
        response = self.request(
            "/approval/v4/instances/" + instance_or_uuid, token=self.tenant_token()
        )
        # Parse only the correlation fields, never consume or persist task/people details.
        raw = response.get("data")
        if not isinstance(raw, dict):
            raise FeishuError("oa_invalid_response")
        fields = ("instance_code", "approval_code", "open_id", "uuid", "status", "reverted", "form")
        try:
            data = GetInstanceResponse(
                {"code": 0, "data": {key: raw.get(key) for key in fields}}
            ).data
        except (TypeError, ValueError, AttributeError, RecursionError):
            raise FeishuError("oa_invalid_response") from None
        if data is None:
            raise FeishuError("oa_invalid_response")
        return {key: getattr(data, key) for key in fields}
