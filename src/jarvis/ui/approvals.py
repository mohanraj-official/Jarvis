"""Shows approval requests (docs/12 §4): one dialog at a time, queued, never stealing focus
from the app you are typing in, with a tray notification when JARVIS is in the background."""

from __future__ import annotations

import logging
from collections import deque

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QWidget

from jarvis.contracts.approvals import ApprovalRequest
from jarvis.contracts.events import Event
from jarvis.ui.components.approval_dialog import ApprovalDialog
from jarvis.ui.context import UiContext

log = logging.getLogger(__name__)


class ApprovalCoordinator(QObject):
    def __init__(self, ctx: UiContext, parent_window: QWidget, notify) -> None:
        super().__init__(parent_window)
        self.ctx = ctx
        self.window = parent_window
        self.notify = notify  # (title, body, level) -> None
        self.queue: deque[ApprovalRequest] = deque()
        self.current: ApprovalDialog | None = None
        ctx.bridge.event.connect(self._on_event)

    def _on_event(self, ev: Event) -> None:
        if ev.topic == "approval.requested":
            req = ApprovalRequest.model_validate(ev.payload)
            views = self.ctx.extras.get("chat_views", [])
            if any(v.shows_inline(req.conversation_id) for v in views):
                return  # the chat on screen shows it on the action card
            self.queue.append(req)
            if not self.window.isVisible() or self.window.isMinimized():
                self.notify("JARVIS needs your approval", req.title, "warning")
            self._show_next()
        elif ev.topic == "approval.resolved":
            rid = ev.payload.get("id")
            self.queue = deque(r for r in self.queue if r.id != rid)
            if self.current is not None and self.current.req.id == rid:
                self.current.withdraw()

    def _show_next(self) -> None:
        if self.current is not None or not self.queue:
            return
        req = self.queue.popleft()
        dlg = ApprovalDialog(req, self.window if self.window.isVisible() else None)
        dlg.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, not self.window.isVisible())
        dlg.decided.connect(self._answer)
        dlg.finished.connect(self._closed)
        self.current = dlg
        dlg.show()

    def _answer(self, approval_id: str, decision: str) -> None:
        self.ctx.bridge.call(
            self.ctx.services.security.answer(approval_id, decision),
            None,
            lambda e: log.warning("approval answer not delivered: %s", e.message),
        )

    def _closed(self, _result: int) -> None:
        if self.current is not None:
            self.current.deleteLater()
        self.current = None
        self._show_next()

    @property
    def pending_count(self) -> int:
        return len(self.queue) + (1 if self.current is not None else 0)
