"""Shared, versioned data contracts (see docs/11_AGENT_AND_TOOL_CONTRACTS.md).

Every layer may import from here. Changing a contract requires an ADR and a bump of
``CONTRACT_VERSION``.
"""

from jarvis.contracts.errors import ErrorCode, ErrorInfo, JarvisError
from jarvis.contracts.events import Event
from jarvis.contracts.tasks import (
    ACTIVE_STATES,
    TERMINAL_STATES,
    ResourceClass,
    TaskSnapshot,
    TaskSpec,
    TaskState,
)

CONTRACT_VERSION = "0.3.1"  # 0.3.1: TaskSnapshot.notify (Phase 15, ADR-038); 0.3.0: agents

__all__ = [
    "ACTIVE_STATES",
    "CONTRACT_VERSION",
    "TERMINAL_STATES",
    "ErrorCode",
    "ErrorInfo",
    "Event",
    "JarvisError",
    "ResourceClass",
    "TaskSnapshot",
    "TaskSpec",
    "TaskState",
]
