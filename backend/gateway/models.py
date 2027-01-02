"""Compatibility exports and explicit registration of all management mappings."""

from gateway.modules.applications.infrastructure.orm import (
    ExecutionToken,
    GatewayApp,
    GatewayAppCategory,
)
from gateway.modules.approvals.infrastructure.orm import Approval, RegexGrantRequest
from gateway.modules.audit.infrastructure.orm import AuditEvent
from gateway.modules.authorization.infrastructure.orm import (
    ObjectGrant,
    RegexGrantRule,
    RegexGrantSource,
)
from gateway.modules.catalog.infrastructure.orm import ApprovedObject
from gateway.modules.execution.infrastructure.orm import SqlRequest
from gateway.modules.identity.infrastructure.orm import (
    Administrator,
    AdminSession,
    FeishuSubject,
    GroupParticipant,
)
from gateway.persistence.base import Base, UpdatedRow

__all__ = [
    "AdminSession",
    "Administrator",
    "Approval",
    "ApprovedObject",
    "AuditEvent",
    "Base",
    "ExecutionToken",
    "FeishuSubject",
    "GatewayApp",
    "GatewayAppCategory",
    "GroupParticipant",
    "ObjectGrant",
    "RegexGrantRequest",
    "RegexGrantRule",
    "RegexGrantSource",
    "SqlRequest",
    "UpdatedRow",
]
