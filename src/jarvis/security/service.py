"""SecurityService: the security core's state and the operations the UI needs.

Owns the loaded policy, PathGuard, PermissionManager, ApprovalService, AuditLog and SecretStore,
plus authorised locations and grants. Every change a user makes here (adding a location,
revoking a grant) is written to the audit log. The ToolExecutor (tools package) uses these
objects; this module never runs tools itself.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.policy import Grant, Workspace
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.data.db import Database
from jarvis.data.repos.security import (
    ApprovalRepository,
    GrantRepository,
    ToolCallRepository,
    WorkspaceRepository,
)
from jarvis.security.approvals import ApprovalService
from jarvis.security.audit import AuditLog, VerifyResult
from jarvis.security.paths_guard import PathGuard, PathRejected, canonicalize
from jarvis.security.permissions import PermissionManager
from jarvis.security.policy import LoadedPolicy, load_policy
from jarvis.security.secrets import SecretStore

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SuggestedLocation:
    label: str
    path: str
    access: str
    exists: bool


def suggested_locations(project_root: Path | None = None) -> list[SuggestedLocation]:
    """First-run defaults (docs/12 §3): personal folders read-only, the JARVIS project folder
    read-and-write. Only folders that exist are pre-selected by the UI."""
    home = Path("~").expanduser()
    out = [
        SuggestedLocation(label, str(home / name), "read", (home / name).is_dir())
        for label, name in (
            ("Documents", "Documents"),
            ("Downloads", "Downloads"),
            ("Desktop", "Desktop"),
            ("Pictures", "Pictures"),
            ("Videos", "Videos"),
            ("Music", "Music"),
        )
    ]
    if project_root is not None:
        out.append(
            SuggestedLocation(
                project_root.name, str(project_root), "read_write", project_root.is_dir()
            )
        )
    return out


class SecurityService:
    def __init__(
        self, db: Database, bus: EventBus, paths: AppPaths, *, secrets: SecretStore | None = None
    ) -> None:
        self.bus = bus
        self.paths = paths
        self.loaded: LoadedPolicy = load_policy(paths.config / "permission_policy.toml")
        self.audit = AuditLog(db)
        self.calls = ToolCallRepository(db)
        self.grant_repo = GrantRepository(db)
        self.workspace_repo = WorkspaceRepository(db)
        self.approvals = ApprovalService(
            ApprovalRepository(db), self.audit, bus, self.loaded.policy.approval_timeout_s
        )
        self.permissions = PermissionManager(self.loaded)
        self.guard = PathGuard(
            self.loaded.policy.sensitive_paths,
            self.loaded.policy.sensitive_names,
            placeholders={"jarvis_data": str(paths.data), "jarvis_logs": str(paths.logs)},
        )
        self.secrets = secrets or SecretStore()

    async def start(self) -> None:
        for g in await self.grant_repo.all():
            self.permissions.add_grant(g)
        self.guard.set_workspaces(await self.workspace_repo.all())
        stale = await self.approvals.repo.expire_open()
        interrupted = await self.calls.mark_interrupted()
        if stale or interrupted:
            log.info(
                "cleaned up after previous run",
                extra={"approvals": stale, "tool_calls": interrupted},
            )
        previous = await self.audit.last("policy.loaded")
        prev_sum = (previous or {}).get("target")
        details: dict[str, Any] = {
            "path": str(self.loaded.path),
            "safe_mode": self.loaded.safe_mode,
        }
        if self.loaded.error:
            details["error"] = self.loaded.error
        if prev_sum and prev_sum != self.loaded.checksum:
            details["previous_checksum"] = prev_sum
            log.warning("permission policy file changed since last start")
            await self.audit.append(
                actor="jarvis",
                action="policy.changed",
                target=self.loaded.checksum,
                outcome="changed",
                details=details,
            )
        await self.audit.append(
            actor="jarvis",
            action="policy.loaded",
            target=self.loaded.checksum,
            outcome="safe_mode" if self.loaded.safe_mode else "ok",
            details=details,
        )

    async def close(self) -> None:
        self.approvals.deny_all()

    # -- approvals -----------------------------------------------------------------------------
    async def answer(self, approval_id: str, decision: str) -> bool:
        """The user's answer from the approval dialog. Runs on the core loop (where the waiting
        future lives); False when the request already ended (timeout or cancelled)."""
        return self.approvals.resolve(approval_id, decision)

    # -- authorised locations --------------------------------------------------------------
    async def last_policy_change(self) -> dict[str, Any] | None:
        """The most recent change of the policy file seen at start-up (from the audit log)."""
        return await self.audit.last("policy.changed")

    async def workspaces(self) -> list[Workspace]:
        return await self.workspace_repo.all()

    async def add_workspace(
        self, raw_path: str, access: str, label: str | None = None, kind: str = "folder"
    ) -> Workspace:
        if access not in ("read", "read_write"):
            raise JarvisError.of(ErrorCode.VALIDATION, "Access must be read or read_write.")
        try:
            path = canonicalize(raw_path)
        except PathRejected as exc:
            raise JarvisError.of(ErrorCode.VALIDATION, str(exc)) from None
        if not path.is_dir():
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"{path} is not an existing folder.")
        sensitive = self.guard.is_sensitive(path)
        if sensitive:
            raise JarvisError.of(
                ErrorCode.PERMISSION_DENIED, f"{path} is {sensitive} and cannot be authorised."
            )
        if path.anchor and Path(path.anchor) == path:
            raise JarvisError.of(
                ErrorCode.VALIDATION, "A whole drive cannot be authorised; choose a folder."
            )
        existing = {os.path.normcase(w.path) for w in await self.workspace_repo.all()}
        if os.path.normcase(str(path)) in existing:
            raise JarvisError.of(ErrorCode.CONFLICT, f"{path} is already authorised.")
        ws = await self.workspace_repo.add(
            str(path), (label or path.name or str(path))[:80], access, kind
        )
        self.guard.set_workspaces(await self.workspace_repo.all())
        await self.audit.append(
            actor="user",
            action="location.added",
            target=str(path),
            outcome=access,
            details={"workspace_id": ws.id},
        )
        self.bus.publish("security.changed", {"what": "locations"})
        return ws

    async def set_workspace_access(self, ws_id: str, access: str) -> None:
        if access not in ("read", "read_write"):
            raise JarvisError.of(ErrorCode.VALIDATION, "Access must be read or read_write.")
        ws = next((w for w in await self.workspace_repo.all() if w.id == ws_id), None)
        if ws is None or not await self.workspace_repo.set_access(ws_id, access):
            raise JarvisError.of(ErrorCode.NOT_FOUND, "That location no longer exists.")
        self.guard.set_workspaces(await self.workspace_repo.all())
        await self.audit.append(
            actor="user",
            action="location.access_changed",
            target=ws.path,
            outcome=access,
            details={"workspace_id": ws_id, "previous": ws.access},
        )
        self.bus.publish("security.changed", {"what": "locations"})

    async def remove_workspace(self, ws_id: str) -> None:
        ws = next((w for w in await self.workspace_repo.all() if w.id == ws_id), None)
        if ws is None:
            return
        await self.workspace_repo.remove(ws_id)
        self.guard.set_workspaces(await self.workspace_repo.all())
        await self.audit.append(
            actor="user",
            action="location.removed",
            target=ws.path,
            outcome="removed",
            details={"workspace_id": ws_id},
        )
        self.bus.publish("security.changed", {"what": "locations"})

    # -- grants --------------------------------------------------------------------------------
    def grants(self) -> list[Grant]:
        return self.permissions.grants()

    async def revoke_grant(self, grant_id: str) -> None:
        grant = self.permissions.remove_grant(grant_id)
        if grant is None:
            return
        if grant.persistent:
            await self.grant_repo.remove(grant_id)
        await self.audit.append(
            actor="user",
            action="grant.revoked",
            target=grant.tool_pattern,
            outcome="revoked",
            details={"grant_id": grant_id, "persistent": grant.persistent},
        )
        self.bus.publish("security.changed", {"what": "grants"})

    async def clear_session_grants(self) -> int:
        n = self.permissions.clear_session()
        if n:
            await self.audit.append(actor="user", action="grant.session_cleared", outcome=str(n))
            self.bus.publish("security.changed", {"what": "grants"})
        return n

    # -- activity ------------------------------------------------------------------------------
    async def recent_calls(self, **filters: Any) -> list[dict[str, Any]]:
        return await self.calls.recent(**filters)

    async def call_audit(self, call_id: str) -> list[dict[str, Any]]:
        return await self.audit.recent(50, target=call_id)

    async def verify_audit(self) -> VerifyResult:
        result = await self.audit.verify()
        await self.audit.append(
            actor="user",
            action="audit.verified",
            outcome="ok" if result.ok else "broken",
            details={"entries": result.entries, "first_bad_seq": result.first_bad_seq},
        )
        return result
