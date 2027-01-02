"""Pure object authorization over a request-local snapshot of effective grants."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from gateway.modules.authorization.contracts import GrantSubject
from gateway.modules.catalog.contracts import ResourceKey

MAX_REFERENCES = 64


@dataclass(frozen=True, slots=True)
class FeishuAccess:
    token_id: str
    tenant: str
    app_id: str
    sender: str
    subject: GrantSubject

    def __post_init__(self) -> None:
        if self.subject.app_id != self.app_id:
            raise ValueError("subject outside application")
        if self.subject.kind == "group" and self.subject.union_id is not None:
            raise ValueError("a group cannot inherit personal grants")
        if self.subject.kind == "person" and self.subject.subject_id != (
            self.subject.union_id or self.sender
        ):
            raise ValueError("personal identity mismatch")

    @property
    def actor(self) -> str:
        return f"agent:{self.token_id}"


@dataclass(frozen=True, slots=True)
class EmployeeAccess:
    employee_id: str
    authorization_id: str
    client_id: str

    @property
    def actor(self) -> str:
        return f"enterprise:{self.employee_id}"


@dataclass(frozen=True, slots=True)
class AccessRequest:
    request_id: str
    context: FeishuAccess | EmployeeAccess
    source: str
    tool: str
    policy_version: str | int
    resources: frozenset[ResourceKey]


@dataclass(frozen=True, slots=True)
class Denied:
    request: AccessRequest
    reason: str


@dataclass(frozen=True, slots=True)
class Allowed:
    request: AccessRequest
    grant_ids: tuple[str, ...]
    metadata_scope: tuple[ResourceKey, ...] | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.metadata_scope is not None and any(
            key.source_id != self.request.source for key in self.metadata_scope
        ):
            raise ValueError("metadata outside admission source")


def decide(
    request: AccessRequest,
    effective: Mapping[ResourceKey, tuple[str, ...]],
    *,
    include_catalog: bool = False,
) -> Allowed | Denied:
    enterprise = isinstance(request.context, EmployeeAccess)
    missing = "object_denied" if enterprise else "object_not_granted"
    if len(request.resources) > MAX_REFERENCES:
        return Denied(request, "object_denied" if enterprise else "unsupported_sql")
    required = set(request.resources)
    if include_catalog:
        required.update(effective)
    ids: list[str] = []
    for key in sorted(required):
        grants = effective.get(key)
        if key.source_id != request.source or not grants:
            return Denied(request, missing)
        ids.extend(grants)
    return Allowed(request, tuple(ids))
