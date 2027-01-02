"""One management mapping per table, independent of its consumers."""

import ast
from importlib import import_module
from pathlib import Path

from sqlalchemy import Table

from gateway import models
from gateway.persistence.base import Base

ROOT = Path(__file__).parents[2] / "gateway"


def test_complete_mapping_registry_and_legacy_exports() -> None:
    owners = {
        "identity": "administrators admin_sessions feishu_subjects feishu_group_participants",
        "applications": "execution_tokens gateway_apps gateway_app_categories",
        "catalog": "approved_objects",
        "approvals": "approvals regex_grant_requests",
        "authorization": "object_grants regex_grant_rules regex_grant_sources",
        "execution": "sql_requests",
        "audit": "audit_events",
    }
    expected = {table: owner for owner, tables in owners.items() for table in tables.split()}
    assert models.Base is Base
    assert set(Base.metadata.tables) == set(expected)
    assert len(Base.registry.mappers) == len(expected)
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        assert isinstance(mapper.local_table, Table)
        owner = expected[mapper.local_table.key]
        module = import_module(f"gateway.modules.{owner}.infrastructure.orm")
        assert getattr(module, cls.__name__) is getattr(models, cls.__name__) is cls


def test_mappings_only_depend_on_database_primitives() -> None:
    for path in (ROOT / "modules").glob("*/infrastructure/orm.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert node.level == 0
                names = [node.module or ""]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                assert (
                    name.split(".")[0] not in {"gateway", "fastapi", "pydantic"}
                    or name == "gateway.persistence.base"
                ), path
