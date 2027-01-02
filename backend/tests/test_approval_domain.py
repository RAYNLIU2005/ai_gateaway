from datetime import UTC, datetime
from uuid import uuid4

import pytest

from gateway.modules.analytics.usage import UsageWindow
from gateway.modules.approvals.domain import (
    ApprovalRequest,
    ApprovalSnapshot,
    EnterpriseDecision,
    ManualDenial,
)
from gateway.modules.authorization.contracts import GrantSources
from gateway.modules.catalog.contracts import ResourceKey, ResourceVersion


def test_approval_lock_snapshot() -> None:
    request = ApprovalRequest("tenant", "owner", "pending", "queued", 2)
    assert request.manual_denial("other", "owner") is ManualDenial.TENANT
    assert request.manual_denial("tenant", "owner") is ManualDenial.OA
    assert request.accepts_poll("tenant", 2)
    assert not request.accepts_poll("tenant", 1)
    assert not request.accepts_poll("other", 2)
    closed = ApprovalRequest("tenant", "owner", "approved", None, 2)
    assert closed.manual_denial("tenant", "other") is ManualDenial.CLOSED
    assert not closed.accepts_poll("tenant", 2)
    assert closed.manual_denial("tenant", "owner") is ManualDenial.SELF


def test_oa_snapshot_binds_request_template_and_applicant() -> None:
    key = uuid4()
    snapshot = ApprovalSnapshot(key, "template", "person", "instance")
    assert snapshot.matches("INSTANCE", str(key), "TEMPLATE", "person")
    assert not snapshot.matches("wrong", str(key), "template", "person")
    assert not snapshot.matches("instance", str(key), "template", "other")
    assert not snapshot.matches("instance", str(uuid4()), "template", "person")


@pytest.mark.parametrize(
    "status,state",
    [
        ("APPROVED", "approved_pending_grant"),
        ("CANCELED", "withdrawn"),
        ("DELETED", "withdrawn"),
        ("REJECTED", "rejected"),
        ("PENDING", "submitted"),
        ("OTHER", "review"),
    ],
)
def test_grant_requires_verified_approval(status: str, state: str) -> None:
    decision = EnterpriseDecision.after_poll("submitted", 1, status, None)
    assert decision.state == state
    assert decision.activate == (status == "APPROVED")
    for problem in ("oa_instance_mismatch", "timeout"):
        failed = EnterpriseDecision.after_poll("approved_pending_grant", 10, status, problem)
        assert not failed.activate and failed.state == "review"


def test_direct_removal_requires_remaining_regex_source() -> None:
    assert GrantSources(True, None, ("rule",)).removable_direct
    assert not GrantSources(True, None, ()).removable_direct
    assert not GrantSources(True, "oa", ("rule",)).removable_direct
    assert not GrantSources(False, None, ("rule",)).removable_direct


def test_resource_identity_includes_source_and_generation() -> None:
    key = ResourceKey("a", "dwd", "orders")
    assert key != ResourceKey("b", "dwd", "orders")
    assert ResourceVersion(key, uuid4()) != ResourceVersion(key, uuid4())


def test_usage_projection_keeps_empty_buckets_and_observation_cutoff() -> None:
    now = datetime(2026, 12, 1, 12, 30, tzinfo=UTC)
    window = UsageWindow.for_range(now, "today")
    counts, trend = window.summarize([(window.start, "failed", 2), (window.start, "succeeded", 1)])
    assert window.observed_until == now and len(trend) == 24
    assert counts == {"total": 3, "failed": 2, "succeeded": 1}
    assert trend[0][1] == 3 and trend[-1][1] == 0
    assert UsageWindow.for_range(now, "yesterday").observed_until == window.start
