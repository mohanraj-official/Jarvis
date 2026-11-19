"""Origin tracking scaffolding (docs/12 §6, docs/11 §4.3). The full prompt-injection suite is
Phase 16; this module defines the rule the executor and agents use from Phase 6 on.

A turn starts TRUSTED (the user typed or said it). As soon as the turn reads untrusted content
(a web page, a file's contents, OCR text, a tool output marked untrusted), later tool calls in
the same turn are UNTRUSTED unless they directly continue what the user asked for. UNTRUSTED
calls of level ≥ 2 or with any risk flag are always asked (PermissionManager) and the approval
shows where the content came from.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from jarvis.contracts.tools import ToolResult, TrustLevel


@dataclass
class TurnOrigin:
    """Tracks the trust state of one agent turn."""

    sources: list[str] = field(default_factory=list)

    @property
    def level(self) -> TrustLevel:
        return TrustLevel.UNTRUSTED if self.sources else TrustLevel.TRUSTED

    def saw(self, result: ToolResult, source: str) -> None:
        """Record a tool result; untrusted output taints the rest of the turn."""
        if result.trust is TrustLevel.UNTRUSTED and source not in self.sources:
            self.sources.append(source)

    def saw_content(self, source: str) -> None:
        if source not in self.sources:
            self.sources.append(source)
