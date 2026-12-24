import io
import json
from typing import Any

import pytest

from gateway.errors import ApiError
from gateway.feishu_user_sync import ContactIdentity, FeishuContactClient, GroupIdentity


class Response(io.BytesIO):
    code = 200

    def __init__(self, body: dict[str, Any]) -> None:
        super().__init__(json.dumps(body).encode())


@pytest.mark.parametrize(
    "user",
    [
        {"open_id": "ou_other", "union_id": "on_fixture"},
        {"open_id": "ou_fixture", "union_id": "on_fixture", "is_cross_tenant": True},
        {"open_id": "ou_fixture"},
        {"open_id": "ou_fixture", "union_id": "wrong"},
    ],
)
def test_invalid_contact_never_produces_an_identity(
    monkeypatch: pytest.MonkeyPatch, user: dict[str, Any]
) -> None:
    client = FeishuContactClient("cli_fixture", "fixture")
    monkeypatch.setattr(client, "tenant_token", lambda: "t-fixture")
    monkeypatch.setattr(
        client.opener, "open", lambda *a, **kw: Response({"code": 0, "data": {"user": user}})
    )
    with pytest.raises(ApiError) as exc:
        client.lookup("ou_fixture")
    assert exc.value.code == "feishu_identity_unverified"


def test_contact_parses_name(monkeypatch: pytest.MonkeyPatch) -> None:
    client = FeishuContactClient("cli_fixture", "fixture")
    monkeypatch.setattr(client, "tenant_token", lambda: "t-fixture")
    monkeypatch.setattr(
        client.opener,
        "open",
        lambda *a, **kw: Response(
            {
                "code": 0,
                "data": {
                    "user": {
                        "open_id": "ou_fixture",
                        "union_id": "on_fixture",
                        "name": " 测试名称 ",
                    }
                },
            }
        ),
    )
    assert client.lookup("ou_fixture") == ContactIdentity("on_fixture", "测试名称")


def test_group_parses_name(monkeypatch: pytest.MonkeyPatch) -> None:
    client = FeishuContactClient("cli_fixture", "fixture")
    monkeypatch.setattr(client, "tenant_token", lambda: "t-fixture")
    monkeypatch.setattr(
        client.opener,
        "open",
        lambda *a, **kw: Response({"code": 0, "data": {"name": " 测试群组 "}}),
    )
    assert client.lookup_group("oc_fixture") == GroupIdentity("测试群组")
