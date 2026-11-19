"""Permission policy contracts (docs/12 §1–3)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from jarvis.contracts.tools import PermissionLevel


class Effect(StrEnum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class PolicyDecision(BaseModel):
    effect: Effect
    reasons: list[str]  # human-readable, shown in approvals and the Activity page
    allowed_decisions: list[Literal["allow_once", "allow_session", "allow_always", "deny"]] = []
    deny_code: Literal["E_PERMISSION_DENIED", "E_POLICY_VIOLATION"] | None = None
    grant_id: str | None = None  # the grant that allowed it, if any


class ToolRule(BaseModel):
    """One entry of ``[tools]`` in config/permission_policy.toml."""

    model_config = ConfigDict(extra="forbid")

    default: Literal["allow", "ask", "deny"]
    session_grant: bool = True  # may "Allow for this session" be offered?
    always_grant: bool = False  # may "Always allow" be offered?


class PolicyFile(BaseModel):
    """Validated contents of config/permission_policy.toml."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    max_level_trusted: PermissionLevel = PermissionLevel.ELEVATED
    max_level_untrusted: PermissionLevel = PermissionLevel.NORMAL
    approval_timeout_s: int = Field(default=300, ge=10, le=3600)
    tools: dict[str, ToolRule]  # glob pattern -> rule; most specific (longest) pattern wins
    sensitive_paths: list[str]  # always denied; ``%VAR%`` expanded; globs allowed
    sensitive_names: list[str]  # file-name globs denied anywhere (``*.kdbx``, ``.env``)


class Workspace(BaseModel):
    id: str
    path: str
    label: str
    access: Literal["read", "read_write"]
    kind: Literal["folder", "dev_project"] = "folder"
    created_at: datetime


class Grant(BaseModel):
    id: str
    tool_pattern: str
    effect: Literal["allow", "deny"] = "allow"
    scope: dict[str, str] = {}
    persistent: bool  # False = this session only (kept in memory)
    created_at: datetime
    expires_at: datetime | None = None
    note: str | None = None
