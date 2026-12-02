from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from gateway import schemas as s
from gateway.config import Settings
from gateway.main import create_app


@pytest.fixture
def gateway_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in {
        "SQL_ORIGINAL_KEY": Fernet.generate_key().decode(),
        "FEISHU_TENANT_KEY": "tenant_pilot",
        "FEISHU_OA_ENABLED": "false",
        "MANAGEMENT_DB_HOST": "db.example.invalid",
        "MANAGEMENT_DB_NAME": "management",
        "MANAGEMENT_DB_USER": "management_app",
        "MANAGEMENT_DB_PASSWORD": "test-only",
        "EXECUTION_DB_HOST": "db.example.invalid",
        "EXECUTION_DB_NAME": "business",
        "EXECUTION_DB_USER": "business_reader",
        "EXECUTION_DB_PASSWORD": "test-only",
        "ADMIN_ORIGIN": "https://admin.example.invalid",
        "SECURE_COOKIE": "true",
        "LDAP_URI": "ldaps://ldap.example.invalid",
        "LDAP_ALLOW_PLAINTEXT": "false",
        "LDAP_BASE_DN": "dc=example,dc=invalid",
        "LDAP_BIND_DN": "cn=reader,dc=example,dc=invalid",
        "LDAP_BIND_PASSWORD": "example-only",
    }.items():
        monkeypatch.setenv(f"GATEWAY_{key}", value)
    monkeypatch.delenv("GATEWAY_SWAGGER_UI_ENABLED", raising=False)


def make_client(root_path: str = "") -> TestClient:
    settings = Settings.from_env()
    app = create_app(settings)
    # Exercise documentation without opening LDAP or database connections.
    app.state.services = SimpleNamespace(settings=settings)
    return TestClient(app, root_path=root_path)


def test_swagger_disabled_by_default_preserves_openapi(gateway_env: None) -> None:
    client = make_client()
    assert client.get("/docs").status_code == 404
    assert client.get("/docs/assets/swagger-ui-bundle.js").status_code == 404
    assert client.get("/openapi.json").status_code == 200


def test_agent_authorized_objects_openapi(gateway_env: None) -> None:
    api = make_client().get("/openapi.json").json()
    route = api["paths"]["/api/sql-authorized-objects"]["post"]
    assert route["security"] == [{"AgentExecutionToken": []}]
    schemas = api["components"]["schemas"]
    request = schemas["AuthorizedObjectsQuery"]
    assert request["additionalProperties"] is False
    assert set(request["properties"]) == set(request["required"]) == {"feishu_context"}
    assert set(schemas["AuthorizedObjectsResult"]["required"]) == {"request_id", "items"}
    for status in ("401", "403", "413", "415", "422", "503"):
        response = route["responses"][status]["content"]["application/json"]["schema"]
        assert response["$ref"] == "#/components/schemas/ErrorResponse"


def test_enabled_swagger_uses_only_local_assets_and_disables_submissions(
    gateway_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline = make_client().get("/openapi.json").json()
    monkeypatch.setenv("GATEWAY_SWAGGER_UI_ENABLED", "true")
    client = make_client(root_path="/gateway")
    page = client.get("/gateway/docs")
    assert page.status_code == 200
    assert "url: '/gateway/openapi.json'" in page.text
    assert '"supportedSubmitMethods": []' in page.text
    assert '"persistAuthorization": false' in page.text
    assert '"validatorUrl": null' in page.text
    assert "http://" not in page.text and "https://" not in page.text
    for asset, media_type in (
        ("swagger-ui-bundle.js", "text/javascript"),
        ("swagger-ui.css", "text/css"),
        ("favicon-32x32.png", "image/png"),
    ):
        path = f"/gateway/docs/assets/{asset}"
        assert path in page.text
        resource = client.get(path)
        assert resource.status_code == 200
        assert resource.headers["content-type"].startswith(media_type)
        assert resource.content
    assert client.get("/gateway/docs/assets/package.json").status_code == 404
    assert client.get("/gateway/docs/oauth2-redirect").status_code == 404
    # FastAPI can add a deployment prefix to `servers`; operations and schemas are unchanged.
    schema_response = client.get("/gateway/openapi.json")
    assert schema_response.status_code == 200
    schema = schema_response.json()
    assert schema["paths"] == baseline["paths"]
    assert schema["components"] == baseline["components"]
    assert make_client().get("/openapi.json").json() == baseline


def test_invalid_swagger_switch_is_rejected(
    gateway_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GATEWAY_SWAGGER_UI_ENABLED", "yes")
    with pytest.raises(ValueError, match="GATEWAY_SWAGGER_UI_ENABLED must be true or false"):
        Settings.from_env()


@pytest.mark.parametrize("value", [None, "", "invalid tenant"])
def test_gateway_requires_configured_tenant_without_oa(
    gateway_env: None, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    assert Settings.from_env().feishu_tenant_key == "tenant_pilot"
    if value is None:
        monkeypatch.delenv("GATEWAY_FEISHU_TENANT_KEY")
    else:
        monkeypatch.setenv("GATEWAY_FEISHU_TENANT_KEY", value)
    with pytest.raises(ValueError, match="GATEWAY_FEISHU_TENANT_KEY"):
        Settings.from_env()


def test_openapi_does_not_offer_tenant_as_an_input(gateway_env: None) -> None:
    api = make_client().get("/openapi.json").json()
    for name in ("TokenCreate", "ApprovalCreate", "DirectGrantCreate", "FeishuContext"):
        assert "tenant_key" not in api["components"]["schemas"][name]["properties"]
    params = api["paths"]["/api/admin/feishu-subjects/{subject_type}/{subject_id}/object-catalog"][
        "get"
    ]["parameters"]
    assert "tenant_key" not in {param["name"] for param in params}


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (s.TokenCreate, {"name": "Agent", "app_id": "cli_fixture", "expires_in_days": 1}),
        (
            s.DirectGrantCreate,
            {"app_id": "cli_fixture", "objects": [{"schema": "pilot", "object_name": "orders"}]},
        ),
        (
            s.ApprovalCreate,
            {
                "subject_type": "person",
                "subject_id": "ou_fixture",
                "app_id": "cli_fixture",
                "objects": [{"schema": "pilot", "object_name": "orders"}],
                "reason": "Fixture",
            },
        ),
        (
            s.FeishuContext,
            {
                "chat_type": "p2p",
                "chat_id": "oc_fixture",
                "sender_open_id": "ou_fixture",
                "app_id": "cli_fixture",
                "message_id": "om_fixture",
            },
        ),
    ],
)
def test_request_models_reject_tenant_key(
    model: type[BaseModel], payload: dict[str, object]
) -> None:
    model.model_validate(payload)
    with pytest.raises(ValidationError) as error:
        model.model_validate({**payload, "tenant_key": "tenant_pilot"})
    assert [(item["loc"], item["type"]) for item in error.value.errors()] == [
        (("tenant_key",), "extra_forbidden")
    ]


def test_openapi_has_no_tenant_key_properties(gateway_env: None) -> None:
    schemas = make_client().get("/openapi.json").json()["components"]["schemas"]
    assert [
        name for name, schema in schemas.items() if "tenant_key" in schema.get("properties", {})
    ] == []


def test_audit_response_hides_tenant_without_changing_stored_details() -> None:
    details = {"tenant_key": "tenant_fixture", "app_id": "cli_fixture", "grant_ids": ["grant"]}
    audit = s.AuditEvent.model_validate(
        {
            "id": 1,
            "request_id": None,
            "actor": "admin",
            "action": "grant.direct_created",
            "resource": "object",
            "created_at": "2026-12-01T00:00:00Z",
            "details": details,
        }
    )
    assert audit.model_dump(mode="json")["details"] == {
        "app_id": "cli_fixture",
        "grant_ids": ["grant"],
    }
    assert details["tenant_key"] == "tenant_fixture"


@pytest.mark.parametrize(
    "name", ["ExecutionCreate", "AuthorizedObjectsQuery", "AgentApprovalCreate"]
)
def test_single_business_database_has_no_source_selector(gateway_env: None, name: str) -> None:
    schema = make_client().get("/openapi.json").json()["components"]["schemas"][name]
    assert schema["additionalProperties"] is False
    assert "data_source_id" not in schema["properties"]
    assert "data_source_id" not in schema["required"]
