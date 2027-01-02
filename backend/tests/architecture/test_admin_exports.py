"""Keep the original admin API importable while callers depend on its owners."""

import ast
from pathlib import Path

from gateway.admin import access, audit, common, dependencies, queries, sessions


def test_admin_legacy_exports_have_one_owner() -> None:
    owners = {
        dependencies: "User Editor ID SubjectID EventID Limit Offset RecordFilter RequestFilter services",
        access: "RECORD_READ_ROLES require",
        sessions: "management_session mutation",
        audit: "event",
        queries: "registered_admin_name registered_subject_name list_page",
    }
    assert set(common.__all__) == {name for names in owners.values() for name in names.split()}
    for module, names in owners.items():
        for name in names.split():
            assert getattr(common, name) is getattr(module, name)


def test_common_is_only_a_compatibility_module() -> None:
    tree = ast.parse(Path(common.__file__).read_text())
    assert not any(
        isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for n in ast.walk(tree)
    )
