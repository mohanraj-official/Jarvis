"""Approval contract (docs/11 §6)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.tools import ActionPreview, PermissionLevel, RiskFlag

DecisionKind = Literal["allow_once", "allow_session", "allow_always", "deny"]


class ApprovalRequest(BaseModel):
    id: str
    call_id: str
    tool: str
    title: str
    level: PermissionLevel
    risks: list[RiskFlag] = []
    user_intent: str | None = None
    rationale: str | None = None  # labelled "JARVIS's reason" in the UI; never trusted
    args_summary: dict[str, str] = {}
    preview: ActionPreview | None = None
    untrusted_sources: list[str] = []
    conversation_id: str | None = None  # shown inline in that chat when it is on screen
    allowed_decisions: list[DecisionKind]
    default_decision: DecisionKind = "deny"  # what Enter/Esc map to (never allow when destructive)
    requested_at: datetime
    expires_at: datetime


class ApprovalDecision(BaseModel):
    id: str
    decision: Literal["allow_once", "allow_session", "allow_always", "deny", "timeout"]
    decided_at: datetime
