from __future__ import annotations

import json
import re
from typing import Any

from lark_oapi.api.approval.v4 import CreateInstanceResponse, GetInstanceResponse, InstanceCreate

from .config import FeishuOASettings
from .feishu_http import FeishuError as FeishuError
from .feishu_http import FeishuHTTPClient

INSTANCE_ID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}\Z")


class FeishuOAClient(FeishuHTTPClient):
    def __init__(self, settings: FeishuOASettings) -> None:
        super().__init__(settings.app_id, settings.app_secret, "oa")
        self.settings = settings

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
