from __future__ import annotations

import io
import json
from typing import Any
from urllib.request import Request

import pytest

from gateway.admin.models import Approval
from gateway.config import FeishuOASettings
from gateway.feishu_oa import FeishuError, FeishuOAClient
from gateway.oa_approvals import verify_instance

CONFIG = FeishuOASettings(
    "cli_fixture",
    "synthetic-secret",
    "tenant_fixture",
    "B06790F9-DA58-4F2B-9ACB-8570BF0A2153",
    "reason",
    "details",
    "object",
)
APPLICANT = "ou_00000000000000000000000000000001"
INSTANCE = "0A79FCED-F52F-4C78-9586-B5EE305F2140"
UUID = "8ca1c9c7-8c23-4bbb-ac2d-b0cf11308e70"
FORM = [{"id": "reason", "type": "textarea", "value": "联调"}]


class Response(io.BytesIO):
    code = 200

    def __init__(self, body: dict[str, Any]) -> None:
        super().__init__(json.dumps(body).encode())


def test_sdk_create_serializes_form_and_poll_reuses_tenant_token(monkeypatch: pytest.MonkeyPatch):
    client = FeishuOAClient(CONFIG)
    requests: list[Request] = []

    def send(req: Request, *, timeout: int) -> Response:
        assert timeout == 8
        requests.append(req)
        if req.full_url.endswith("tenant_access_token/internal"):
            data = req.data
            assert isinstance(data, bytes)
            assert json.loads(data) == {
                "app_id": CONFIG.app_id,
                "app_secret": CONFIG.app_secret,
            }
            return Response({"code": 0, "tenant_access_token": "t-fixture", "expire": 7200})
        assert req.headers["Authorization"] == "Bearer t-fixture"
        if req.get_method() == "POST":
            data = req.data
            assert isinstance(data, bytes)
            body = json.loads(data)
            assert body == {
                "approval_code": CONFIG.approval_code,
                "open_id": APPLICANT,
                "uuid": UUID,
                "form": body["form"],
            }
            assert json.loads(body["form"]) == FORM
            return Response({"code": 0, "data": {"instance_code": INSTANCE}})
        assert req.full_url.endswith(f"/approval/v4/instances/{INSTANCE}")
        return Response(
            {
                "code": 0,
                "data": {
                    "instance_code": INSTANCE,
                    "uuid": UUID,
                    "form": json.dumps(FORM),
                    "status": "APPROVED",
                    "task_list": {"ignored": 1},
                },
            }
        )

    monkeypatch.setattr(client.opener, "open", send)
    assert client.create(CONFIG.approval_code, APPLICANT, UUID, FORM) == INSTANCE
    out = client.get(INSTANCE)
    assert out["status"] == "APPROVED" and "task_list" not in out
    assert len(requests) == 3
    assert all(req.full_url.startswith("https://open.feishu.cn/open-apis/") for req in requests)
    with pytest.raises(FeishuError, match="oa_invalid_response"):
        client.get("../instances")
    assert len(requests) == 3


def test_feishu_errors_do_not_expose_remote_message(monkeypatch: pytest.MonkeyPatch):
    client = FeishuOAClient(CONFIG)
    monkeypatch.setattr(
        client.opener,
        "open",
        lambda *a, **kw: Response(
            {"code": 60012, "msg": "synthetic upstream confidential payload"},
        ),
    )
    with pytest.raises(FeishuError, match="^feishu_60012$"):
        client.tenant_token()


def test_malformed_create_data_becomes_retryable_error(monkeypatch: pytest.MonkeyPatch):
    client = FeishuOAClient(CONFIG)
    monkeypatch.setattr(client, "tenant_token", lambda: "t-fixture")
    monkeypatch.setattr(client.opener, "open", lambda *a, **kw: Response({"code": 0, "data": []}))
    with pytest.raises(FeishuError, match="^oa_invalid_response$"):
        client.create(CONFIG.approval_code, APPLICANT, UUID, FORM)


def test_malformed_reverted_flag_cannot_approve_instance():
    row = Approval(
        id=UUID.replace("-", ""),
        oa_instance_code=INSTANCE,
        oa_definition_code=CONFIG.approval_code,
        oa_applicant_open_id=APPLICANT,
        oa_form=FORM,
    )
    data = {
        "instance_code": INSTANCE,
        "approval_code": CONFIG.approval_code,
        "open_id": APPLICANT,
        "uuid": UUID,
        "form": json.dumps(FORM),
        "status": "APPROVED",
        "reverted": "true",
    }
    with pytest.raises(FeishuError, match="^oa_instance_mismatch$"):
        verify_instance(row, data)
    assert verify_instance(row, {**data, "reverted": True}) == (INSTANCE, "CANCELED")
