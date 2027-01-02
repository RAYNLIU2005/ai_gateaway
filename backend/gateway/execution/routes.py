"""Compatibility exports for the original Agent HTTP entry point."""

from gateway.entrypoints.http.agent import (
    AUTHORIZED_OBJECTS_PATH as AUTHORIZED_OBJECTS_PATH,
)
from gateway.entrypoints.http.agent import (
    EXECUTION_PATH as EXECUTION_PATH,
)
from gateway.entrypoints.http.agent import (
    agent_bearer as agent_bearer,
)
from gateway.entrypoints.http.agent import (
    authorized_objects as authorized_objects,
)
from gateway.entrypoints.http.agent import (
    execute as execute,
)
from gateway.entrypoints.http.agent import (
    router as router,
)
from gateway.entrypoints.http.execution import run_admitted as run_admitted
from gateway.modules.applications.agent_tokens import lookup_agent_token as lookup_agent_token
from gateway.modules.applications.agent_tokens import require_agent_scope as require_agent_scope
from gateway.modules.audit.agent import (
    audit_authorized_objects_denial as audit_authorized_objects_denial,
)
from gateway.modules.audit.agent import audit_denial as audit_denial
from gateway.modules.execution.agent import admit as admit
from gateway.modules.execution.agent import list_authorized_objects as list_authorized_objects
from gateway.modules.execution.contracts import Admission as Admission
from gateway.modules.identity.feishu_sync import sync_feishu_subject as sync_feishu_subject
