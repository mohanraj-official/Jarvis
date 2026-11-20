"""Origin tracking (docs/12 §6, docs/11 §4.3; completed in Phase 16).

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
    """Tracks the trust state of one agent turn, and its provenance graph: for every tool call
    proposed after untrusted content arrived, which untrusted results were in view (edges
    source → call). The approval shows the sources; the trace keeps the graph."""

    sources: list[str] = field(default_factory=list)
    # [{"call": tool, "call_id": id, "from": [sources]}]
    graph: list[dict] = field(default_factory=list)

    def record_call(self, tool: str, call_id: str = "") -> dict | None:
        """Note a proposed call; returns its provenance edge (None if the turn is trusted)."""
        if not self.sources:
            return None
        edge = {"call": tool, "call_id": call_id, "from": list(self.sources)}
        self.graph.append(edge)
        return edge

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
