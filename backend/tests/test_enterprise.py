"""Security contracts independent of LDAP credentials or business fixtures."""

import time
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from gateway.enterprise import identity, mcp
from gateway.enterprise.tools import MODELS, build
from gateway.errors import ApiError
from gateway.execution.sql_policy import prepare_sql


@pytest.fixture
def claims(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    for k, v in {
        "ISSUER": "https://issuer.test",
        "ORIGIN": "https://gateway.test",
        "DIRECTORY": "ldap",
        "CLIENTS": "cli",
        "WEB_CLIENT": "workspace",
    }.items():
        monkeypatch.setenv("GATEWAY_ENTERPRISE_" + k, v)
    now = int(time.time())
    return dict(
        iss="https://issuer.test",
        directory="ldap",
        sub="user",
        stable_id="stable",
        preferred_username="employee",
        name="Employee",
        active=True,
        directory_active=True,
        scope="gateway.read",
        aud="https://gateway.test/mcp",
        sid="authorization",
        exp=now + 600,
        iat=now,
        auth_time=now,
        client_id="cli",
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("aud", "other"),
        ("iss", "https://other.test"),
        ("sid", ""),
        ("directory_active", False),
        ("active", False),
        ("exp", 0),
        ("client_id", "workspace"),
        ("scope", "workspace"),
        ("stable_id", None),
        ("directory", "other"),
    ],
)
def test_claim_isolation(claims: dict[str, Any], key: str, value: Any) -> None:
    identity.validate(claims, False)
    with pytest.raises(ApiError):
        identity.validate({**claims, key: value}, False)
    with pytest.raises(ApiError):
        identity.validate(claims, True)


@pytest.mark.parametrize("name", list(MODELS))
def test_tools_reject_context(name: str) -> None:
    for extra in (
        "authorization",
        "feishu_context",
        "tenant",
        "employee_id",
        "grant_ids",
        "database",
        "max_rows",
        "source",
    ):
        examples: dict[str, dict[str, Any]] = {
            "list_authorized_objects": {},
            "query_sql": {"sql": "SELECT * FROM test.orders"},
            "describe_table": {"schema": "test", "table": "orders"},
            "read_rows": {"schema": "test", "table": "orders", "columns": ["id"]},
        }
        args = examples[name]
        MODELS[name].model_validate(args)
        with pytest.raises(ValidationError):
            MODELS[name].model_validate({**args, extra: "x"})


def test_bound_filters_and_metadata() -> None:
    args = MODELS["read_rows"].model_validate(
        {
            "schema": "dwd",
            "table": "orders",
            "columns": ["id"],
            "filters": {"customer": "a'b", "date": None},
            "order_by": [{"column": "id", "direction": "desc"}],
        }
    )
    query = build(args)
    assert "a'b" not in query.sql and "IS NULL" in query.sql
    assert prepare_sql(query.sql, len(query.parameters)).references == {("dwd", "orders")}
    meta = build(MODELS["describe_table"].model_validate({"schema": "dwd", "table": "orders"}))
    assert prepare_sql(meta.sql, len(meta.parameters)).metadata_views == {"columns"}
    with pytest.raises(ValidationError):
        MODELS["read_rows"].model_validate(
            {"schema": "dwd", "table": "orders", "columns": ["id; drop table orders"]}
        )


def test_discovery_challenge_boundary(claims: dict[str, Any]) -> None:
    app = FastAPI()
    app.include_router(mcp.router)
    app.state.services = object()
    with TestClient(app) as web:
        assert (
            web.get("/.well-known/oauth-protected-resource/mcp").json()["resource"] == claims["aud"]
        )
        assert web.get("/mcp").status_code == 405
        assert web.post("/mcp", headers={"origin": "https://untrusted.test"}).status_code == 403


def test_json_rpc_handshake(monkeypatch: pytest.MonkeyPatch, claims: dict[str, Any]) -> None:
    app = FastAPI()
    app.include_router(mcp.router)
    app.state.services = object()
    monkeypatch.setattr(
        mcp,
        "authenticate",
        lambda *_: identity.Principal("u", "a", "cli", "user", "employee", "dept", 1),
    )
    monkeypatch.setattr(mcp, "policy", lambda *_: {"tools": ["read_rows"]})
    with TestClient(app) as web:
        headers = {
            "accept": "application/json, text/event-stream",
            "authorization": "Bearer " + claims["sub"],
        }

        def send(method: str, params: dict[str, Any]) -> dict[str, Any]:
            return web.post(
                "/mcp",
                headers=headers,
                json={"id": 7, "jsonrpc": "2.0", "method": method, "params": params},
            ).json()

        assert (
            send(
                "initialize",
                {
                    "clientInfo": {"name": "cli", "version": "1"},
                    "protocolVersion": mcp.PROTOCOL,
                    "capabilities": {},
                },
            )["result"]["protocolVersion"]
            == mcp.PROTOCOL
        )
        assert [t["name"] for t in send("tools/list", {})["result"]["tools"]] == ["read_rows"]
        assert (
            send("tools/call", {"name": "query_sql", "employee_id": "B"})["error"]["code"] == -32602
        )
        assert send("unknown", {})["error"]["code"] == -32601
