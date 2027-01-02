from dataclasses import replace
from typing import Any

import pytest

from gateway.modules.authorization.contracts import GrantSubject
from gateway.modules.authorization.decision import (
    AccessRequest,
    Allowed,
    Denied,
    EmployeeAccess,
    FeishuAccess,
    decide,
)
from gateway.modules.catalog.contracts import ResourceKey
from gateway.modules.execution.contracts import Admission, ExecutionOutcome

KEY = ResourceKey("source", "dwd", "orders")
OTHER = ResourceKey("source", "dwd", "products")
EMPLOYEE = EmployeeAccess("employee", "instance", "client")
GROUP = FeishuAccess("agent", "tenant", "app", "sender", GrantSubject("group", "app", "chat"))
REQUEST = AccessRequest("id", EMPLOYEE, "source", "query_sql", 1, frozenset([KEY]))


def test_different_credentials_keep_actor_and_subject_separate() -> None:
    assert GROUP.actor == "agent:agent" and GROUP.sender != GROUP.subject.subject_id
    assert EMPLOYEE.actor == "enterprise:employee"
    with pytest.raises(ValueError):
        replace(GROUP, app_id="other")
    with pytest.raises(ValueError):
        replace(GROUP, subject=GrantSubject("group", "app", "chat", "union"))
    with pytest.raises(ValueError):
        replace(GROUP, subject=GrantSubject("person", "app", "other"))
    personal = replace(GROUP, subject=GrantSubject("person", "app", "union", "union"))
    assert personal.subject.subject_id == "union"


@pytest.mark.parametrize(
    "context,reason", [(GROUP, "object_not_granted"), (EMPLOYEE, "object_denied")]
)
def test_all_objects_required_and_no_cross_source(
    context: EmployeeAccess | FeishuAccess, reason: str
) -> None:
    request = replace(REQUEST, context=context, resources=frozenset([KEY, OTHER]))
    assert decide(request, {KEY: ("grant",)}) == Denied(request, reason)
    foreign = replace(request, source="elsewhere")
    assert decide(foreign, {KEY: ("g1",), OTHER: ("g2",)}) == Denied(foreign, reason)
    denied: Any = decide(request, {})
    with pytest.raises(TypeError):
        Admission(denied, "SELECT 1")


def test_metadata_basis_and_reference_limit_are_distinct() -> None:
    grants = {KEY: ("a", "b"), OTHER: ("c",)}
    assert decide(REQUEST, grants) == Allowed(REQUEST, ("a", "b"))
    assert decide(REQUEST, grants, include_catalog=True) == Allowed(REQUEST, ("a", "b", "c"))
    many = {replace(KEY, name=str(i)): ("g",) for i in range(65)}
    assert isinstance(decide(replace(REQUEST, resources=frozenset(many)), many), Denied)
    empty = replace(REQUEST, resources=frozenset())
    assert isinstance(decide(empty, many, include_catalog=True), Allowed)
    with pytest.raises(ValueError):
        Allowed(empty, (), (replace(KEY, source_id="other"),))


def test_outcome_rejects_mixed_states() -> None:
    with pytest.raises(ValueError):
        ExecutionOutcome("succeeded", None, 1)
    with pytest.raises(ValueError):
        ExecutionOutcome("failed", "failed", 1, 0, 0, False)


def test_metadata_policy_and_grant_basis_are_bound_to_employee() -> None:
    from unittest.mock import Mock

    from gateway.modules.authorization.objects import authorize

    conn = Mock()
    conn.execute.return_value.fetchall.return_value = [
        {"schema": "dwd", "object_name": "orders", "ids": ["a", "b"]},
        {"schema": "dwd", "object_name": "products", "ids": ["c"]},
    ]
    assert authorize(conn, REQUEST, metadata=True, metadata_enabled=False) == Denied(
        REQUEST, "metadata_disabled"
    )
    assert authorize(conn, REQUEST, metadata=True, metadata_enabled=True) == Allowed(
        REQUEST, ("a", "b", "c"), (KEY, OTHER)
    )
    assert isinstance(
        authorize(conn, replace(REQUEST, tool="read_rows"), metadata=True, metadata_enabled=True),
        Denied,
    )
    assert conn.execute.call_args.args[1] == ("employee", "source")
    assert authorize(conn, REQUEST, metadata=False) == Allowed(REQUEST, ("a", "b"))


def test_empty_metadata_scope_is_not_an_unrestricted_query() -> None:
    from unittest.mock import Mock

    from gateway.modules.authorization.objects import authorize

    conn = Mock()
    conn.execute.return_value.fetchall.return_value = []
    request = replace(REQUEST, resources=frozenset())
    decision = authorize(conn, request, metadata=True, metadata_enabled=True)
    assert isinstance(decision, Allowed)
    assert Admission(decision, "SELECT 1").metadata_scope == ()
