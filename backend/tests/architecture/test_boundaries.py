"""Keep SQL access behind the same adapter for every ingress."""

import ast
from pathlib import Path

from gateway import schemas
from gateway.contracts import authorization, execution, identity
from gateway.enterprise import mcp
from gateway.entrypoints.http import agent
from gateway.entrypoints.http.execution import run_admitted
from gateway.execution import routes

ROOT = Path(__file__).parents[2] / "gateway"


def test_shared_runner_and_legacy_imports() -> None:
    assert mcp.run_admitted is agent.run_admitted is routes.run_admitted is run_admitted
    assert routes.router is agent.router
    assert schemas.ExecutionCreate is execution.ExecutionCreate
    assert schemas.FeishuContext is identity.FeishuContext
    assert schemas.DirectGrantCreate is authorization.DirectGrantCreate


def test_only_warehouse_adapter_opens_execution_connections() -> None:
    users = set()
    for path in ROOT.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "connection"
                and isinstance(node.value, ast.Attribute)
                and node.value.attr == "execution"
            ):
                users.add(path.relative_to(ROOT).as_posix())
    assert users == {"infrastructure/database/warehouse.py"}


def test_modules_do_not_import_protocol_or_bootstrap() -> None:
    forbidden = (
        "fastapi",
        "gateway.entrypoints",
        "gateway.bootstrap",
        "gateway.execution.routes",
        "gateway.main",
        "gateway.infrastructure",
        "gateway.enterprise.mcp",
    )
    for path in (ROOT / "modules").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"Use absolute imports in {path}"
                names = [f"{node.module}.{item.name}" for item in node.names]
            elif isinstance(node, ast.Import):
                names = [item.name for item in node.names]
            else:
                continue
            for name in names:
                assert not any(name == f or name.startswith(f + ".") for f in forbidden), (
                    path,
                    name,
                )


def test_pure_business_rules_have_no_storage_or_transport_dependencies() -> None:
    for module in ("approvals/domain.py", "authorization/decision.py", "analytics/usage.py"):
        path = ROOT / "modules" / module
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            elif isinstance(node, ast.Import):
                names = [item.name for item in node.names]
            else:
                continue
            for name in names:
                assert name.split(".")[0] not in {"sqlalchemy", "psycopg", "fastapi", "pydantic"}, (
                    path
                )
                if name.startswith("gateway."):
                    assert name.startswith("gateway.modules.") and name.endswith(".contracts"), path
