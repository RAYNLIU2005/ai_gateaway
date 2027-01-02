"""Decisions calculated from a locked local request and a verified OA response."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

TERMINAL = {
    "APPROVED": "approved",
    "REJECTED": "rejected",
    "CANCELED": "canceled",
    "DELETED": "deleted",
}


class ManualDenial(StrEnum):
    TENANT = "oa_scope_not_enabled"
    OA = "oa_decision_required"
    SELF = "self_approval_forbidden"
    CLOSED = "already_decided"


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    tenant: str
    requester: str | None
    status: str
    oa_status: str | None
    attempt: int

    def manual_denial(self, tenant: str, actor: str) -> ManualDenial | None:
        if self.tenant != tenant:
            return ManualDenial.TENANT
        if self.oa_status is not None:
            return ManualDenial.OA
        if self.requester == actor:
            return ManualDenial.SELF
        if self.status != "pending":
            return ManualDenial.CLOSED
        return None

    def accepts_poll(self, tenant: str, attempt: int) -> bool:
        return self.tenant == tenant and self.status == "pending" and self.attempt == attempt


@dataclass(frozen=True, slots=True)
class ApprovalSnapshot:
    request_id: UUID
    definition: str | None
    applicant: str | None
    instance: str | None

    def matches(
        self, instance: str, request_id: object, definition: object, applicant: object
    ) -> bool:
        return (
            (self.instance is None or self.instance.lower() == instance.lower())
            and isinstance(request_id, str)
            and request_id.lower() == str(self.request_id)
            and isinstance(definition, str)
            and self.definition is not None
            and definition.lower() == self.definition.lower()
            and applicant == self.applicant
        )


@dataclass(frozen=True, slots=True)
class EnterpriseDecision:
    state: str
    terminal: bool
    activate: bool

    @classmethod
    def after_poll(
        cls, current: str, attempts: int, status: str | None, problem: str | None
    ) -> "EnterpriseDecision":
        if problem:
            review = problem == "oa_instance_mismatch" or attempts >= 10
            return cls("review" if review else current, False, False)
        state = {
            "APPROVED": "approved_pending_grant",
            "REJECTED": "rejected",
            "CANCELED": "withdrawn",
            "DELETED": "withdrawn",
            "PENDING": "submitted",
            None: "submitted",
        }.get(status, "review")
        return cls(state, status not in (None, "PENDING"), status == "APPROVED")
