"""ApprovalService (FR-SEC-004, docs/12 §4).

``request()`` publishes ``approval.requested`` and waits (without blocking other tasks) until the
UI calls ``resolve()``, the request expires (→ ``timeout``, treated as deny), or the waiting call
is cancelled (→ the request is withdrawn and the UI closes its dialog). Every request and
decision is stored in ``approvals`` and the audit log.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import timedelta

from jarvis.contracts.approvals import ApprovalDecision, ApprovalRequest
from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.clock import utc_now
from jarvis.core.events import EventBus
from jarvis.data.repos.security import ApprovalRepository
from jarvis.security.audit import AuditLog

log = logging.getLogger(__name__)


class ApprovalService:
    def __init__(
        self, repo: ApprovalRepository, audit: AuditLog, bus: EventBus, timeout_s: int = 300
    ) -> None:
        self.repo = repo
        self.audit = audit
        self.bus = bus
        self.timeout_s = timeout_s
        self._pending: dict[str, tuple[ApprovalRequest, asyncio.Future[ApprovalDecision]]] = {}

    def pending(self) -> list[ApprovalRequest]:
        return [req for req, _ in self._pending.values()]

    def new_expiry(self):
        return utc_now() + timedelta(seconds=self.timeout_s)

    async def request(self, req: ApprovalRequest) -> ApprovalDecision:
        fut: asyncio.Future[ApprovalDecision] = asyncio.get_running_loop().create_future()
        self._pending[req.id] = (req, fut)
        await self.repo.add(req)
        self.bus.publish("approval.requested", req)
        try:
            remaining = max(0.0, (req.expires_at - utc_now()).total_seconds())
            try:
                decision = await asyncio.wait_for(asyncio.shield(fut), remaining)
            except TimeoutError:
                decision = ApprovalDecision(id=req.id, decision="timeout", decided_at=utc_now())
        except asyncio.CancelledError:
            decision = ApprovalDecision(id=req.id, decision="deny", decided_at=utc_now())
            await asyncio.shield(self._record(req, decision, withdrawn=True))
            raise
        finally:
            self._pending.pop(req.id, None)
        await self._record(req, decision)
        return decision

    async def _record(
        self, req: ApprovalRequest, d: ApprovalDecision, *, withdrawn: bool = False
    ) -> None:
        with contextlib.suppress(Exception):
            await self.repo.decide(req.id, d.decision, d.decided_at)
        await self.audit.append(
            actor="user" if d.decision not in ("timeout",) and not withdrawn else "jarvis",
            action="approval.withdrawn" if withdrawn else "approval.decided",
            target=req.tool,
            level=int(req.level),
            outcome=d.decision,
            details={"approval_id": req.id, "call_id": req.call_id},
        )
        self.bus.publish(
            "approval.resolved", {"id": req.id, "decision": d.decision, "withdrawn": withdrawn}
        )

    def resolve(self, approval_id: str, decision: str) -> bool:
        """Called from the UI (through the bridge). Returns False if no longer pending."""
        entry = self._pending.get(approval_id)
        if entry is None:
            return False
        req, fut = entry
        if decision not in req.allowed_decisions:
            raise JarvisError.of(
                ErrorCode.VALIDATION, f"“{decision}” is not offered for this action."
            )
        if not fut.done():
            fut.set_result(
                ApprovalDecision(id=approval_id, decision=decision, decided_at=utc_now())
            )  # type: ignore[arg-type]
        return True

    def deny_all(self) -> int:
        """Emergency stop / shutdown: deny everything still waiting."""
        n = 0
        for req, fut in list(self._pending.values()):
            if not fut.done():
                fut.set_result(ApprovalDecision(id=req.id, decision="deny", decided_at=utc_now()))
                n += 1
        return n
