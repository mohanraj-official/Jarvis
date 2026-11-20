"""Chat widgets (FR-CHT-001…008): message rendering and a ConversationView that drives the
ConversationService through the bridge. Used by the Assistant page and the floating window.

Streaming: ``chat.token`` deltas are buffered and the Markdown is re-rendered at most every
``RENDER_MS`` (slower when renders get expensive, and not at all while the message is hidden)
so long answers never stall the GUI thread (NFR-PERF-001, ADR-025).
"""

from __future__ import annotations

import re
import time
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from jarvis.contracts.approvals import ApprovalRequest
from jarvis.contracts.chat import MessageRecord
from jarvis.contracts.errors import ErrorCode
from jarvis.contracts.events import Event
from jarvis.contracts.tools import ExecutionContext, ToolCall
from jarvis.core.capabilities import Capability
from jarvis.ui.components.action_card import ActionCard
from jarvis.ui.components.basic import Button, Label
from jarvis.ui.components.composer import Composer
from jarvis.ui.components.feedback import Banner, Spinner, StatusPill
from jarvis.ui.components.markdown_view import MarkdownView
from jarvis.ui.components.memory_item import MemoryCard
from jarvis.ui.components.plan_card import PlanCard
from jarvis.ui.context import UiContext
from jarvis.ui.theme import tokens as t

RENDER_MS = 66  # ≤ 15 Markdown re-renders per second while streaming
MAX_RENDER_MS = 400  # adaptive ceiling when renders are slow (see MessageWidget._render)
CODE_BLOCK = re.compile(r"```[^\n]*\n(.*?)```", re.S)
CHAT_UNAVAILABLE = "Chat needs the local AI engine. Open Models to set it up."


def code_blocks(markdown: str) -> list[str]:
    return [m.group(1).rstrip("\n") for m in CODE_BLOCK.finditer(markdown)]


class MessageWidget(QFrame):
    regenerate_clicked = Signal()
    approval_decided = Signal(str, str)  # approval id, decision
    undo_requested = Signal(str)  # undo id
    edit_clicked = Signal(str)
    open_models = Signal()
    memory_action = Signal(object, str)  # MemoryCard, action
    memory_cards_added = Signal(list)  # [MemoryCard]
    plan_action = Signal(str, str, object)  # message id, action, kept step ids

    def __init__(self, record: MessageRecord, *, compact: bool = False) -> None:
        super().__init__()
        self.record = record
        self.compact = compact
        self._buffer = record.content
        self._dirty = False
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(RENDER_MS)
        self._render_timer.timeout.connect(self._render)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(t.SPACE_1)
        if record.role == "user":
            self.setObjectName("UserMessage")
            row = QHBoxLayout()
            row.addStretch(1)
            bubble = QFrame()
            bubble.setObjectName("UserBubble")
            bl = QVBoxLayout(bubble)
            bl.setContentsMargins(t.SPACE_3, t.SPACE_2, t.SPACE_3, t.SPACE_2)
            self.text = Label(record.content)
            self.text.setWordWrap(True)
            self.text.setMaximumWidth(560 if not compact else 300)
            bl.addWidget(self.text)
            for att in record.attachments:
                note = f"📎 {att.name}" + (" (truncated)" if att.truncated else "")
                chip = Label(note, "muted")
                chip.setToolTip(att.note or f"{att.chars:,} characters read")
                bl.addWidget(chip)
            row.addWidget(bubble)
            lay.addLayout(row)
            self.edit_btn = Button(
                "Edit", "ghost", on_click=lambda: self.edit_clicked.emit(self.record.content)
            )
            self.edit_btn.hide()
            er = QHBoxLayout()
            er.addStretch(1)
            er.addWidget(self.edit_btn)
            lay.addLayout(er)
            return

        self.setObjectName("AssistantMessage")
        head = QHBoxLayout()
        head.setSpacing(t.SPACE_2)
        head.addWidget(Label("JARVIS", "caption"))
        self.model_label = Label("", "muted")
        head.addWidget(self.model_label)
        self.pill = StatusPill()
        self.pill.hide()
        head.addWidget(self.pill)
        head.addStretch(1)
        lay.addLayout(head)
        self.thinking = QWidget()
        tl = QHBoxLayout(self.thinking)
        tl.setContentsMargins(0, 0, 0, 0)
        self.spinner = Spinner()
        tl.addWidget(self.spinner)
        self.thinking_label = Label("Thinking…", "muted")
        tl.addWidget(self.thinking_label)
        tl.addStretch(1)
        lay.addWidget(self.thinking)
        self.actions_box = QVBoxLayout()
        self.actions_box.setSpacing(t.SPACE_1)
        lay.addLayout(self.actions_box)
        self.action_cards: dict[str, ActionCard] = {}
        for act in record.metadata.get("actions", []):
            card = self.action_card(act["call_id"], act.get("title", act["tool"]), act["tool"])
            card.set_status(
                act["status"], act.get("decision"), act.get("error"), act.get("undo_id")
            )
            card.set_files(act.get("inputs") or [], act.get("outputs") or [], act.get("meta") or [])
        self.body = MarkdownView(auto_height=True)
        self.body.setAccessibleName("JARVIS answer")
        lay.addWidget(self.body)
        self.error_box = QVBoxLayout()
        lay.addLayout(self.error_box)
        self.memory_box = QVBoxLayout()
        self.memory_box.setSpacing(t.SPACE_1)
        lay.addLayout(self.memory_box)
        self.plan_card: PlanCard | None = None
        self.memory_cards: dict[str, MemoryCard] = {}
        foot = QHBoxLayout()
        foot.setSpacing(t.SPACE_1)
        self.copy_btn = Button("Copy", "ghost", on_click=self._copy)
        self.code_btns = QHBoxLayout()
        self.regen_btn = Button(
            "Regenerate", "ghost", icon_name="refresh", on_click=self.regenerate_clicked.emit
        )
        self.regen_btn.hide()
        # Stats on their own wrapping line: next to the buttons, a non-wrapping label pushed long
        # answers past the window edge (seen in the Phase 4 screenshots).
        self.meta = Label("", "muted")
        self.meta.setWordWrap(True)
        self.meta.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.meta.setVisible(not compact)
        foot.addWidget(self.copy_btn)
        foot.addLayout(self.code_btns)
        foot.addWidget(self.regen_btn)
        foot.addStretch(1)
        lay.addLayout(foot)
        lay.addWidget(self.meta)
        self.update_record(record)

    def action_card(self, call_id: str, title: str, tool: str) -> ActionCard:
        card = self.action_cards.get(call_id)
        if card is None:
            card = ActionCard(call_id, title, tool)
            card.decided.connect(self.approval_decided)
            card.undo_requested.connect(self.undo_requested)
            self.action_cards[call_id] = card
            self.actions_box.addWidget(card)
        return card

    # -- assistant updates ----------------------------------------------------------------
    def append(self, delta: str) -> None:
        self._buffer += delta
        if self.thinking.isVisible():
            self.thinking.hide()
            self.spinner.stop()
        if not self._render_timer.isActive():
            self._render_timer.start()

    def _render(self) -> None:
        if not self.isVisible():
            # e.g. the floating window, usually hidden, follows the same conversation:
            # render once when shown instead of on every streamed batch.
            self._dirty = True
            return
        self._dirty = False
        started = time.perf_counter()
        self.body.set_markdown(self._buffer)
        cost_ms = (time.perf_counter() - started) * 1000
        # While a model saturates the CPU a render can cost 10x more; refresh less often
        # rather than letting renders queue up (keeps the GUI thread < ~25 % busy).
        self._render_timer.setInterval(int(min(MAX_RENDER_MS, max(RENDER_MS, cost_ms * 4))))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._dirty:
            self._render()

    def _memory_cards(self, mem: dict[str, Any]) -> None:
        """Cards for what this answer remembered or suggested (Phase 8)."""
        added = []
        for suggestion, key in ((False, "saved"), (True, "suggestions")):
            for item in mem.get(key, []):
                if not isinstance(item, dict) or item.get("id") in self.memory_cards:
                    continue
                card = MemoryCard(item, suggestion=suggestion,
                                  on_action=lambda c, a: self.memory_action.emit(c, a))  # fmt: skip
                self.memory_cards[item["id"]] = card
                self.memory_box.addWidget(card)
                added.append(card)
        if added:
            self.memory_cards_added.emit(added)

    def apply_plan(self, plan: dict[str, Any], state: dict[str, Any]) -> None:
        """Show or refresh the plan card (Phase 14)."""
        meta = {**self.record.metadata, "plan": plan, "plan_state": state}
        self.record = self.record.model_copy(update={"metadata": meta})
        if self.plan_card is None:
            self.plan_card = PlanCard(
                plan, state, lambda a, k: self.plan_action.emit(self.record.id, a, k)
            )
            self.memory_box.addWidget(self.plan_card)
        self.plan_card.update_state(state, plan)

    def update_record(self, record: MessageRecord) -> None:
        self.record = record
        if record.role == "user":
            return
        streaming = record.status == "streaming"
        if not streaming:
            self._render_timer.stop()
            self._buffer = record.content
            self._render()
        elif record.content:
            self._buffer = record.content
            self._render()
        waiting = streaming and not self._buffer
        self.thinking.setVisible(waiting)
        if waiting:
            self.spinner.start()
        else:
            self.spinner.stop()
        self.model_label.setText(record.model or record.metadata.get("profile", ""))
        md = record.metadata
        if record.status == "cancelled":
            self.pill.set_status("Stopped", "neutral")
            self.pill.show()
        elif record.status == "error":
            self.pill.set_status("Failed", "danger")
            self.pill.show()
        elif md.get("truncated"):
            self.pill.set_status("Cut off at the length limit", "warning")
            self.pill.show()
        else:
            self.pill.hide()
        if not streaming:
            self._memory_cards(md.get("memory") or {})
            if md.get("plan"):
                self.apply_plan(md["plan"], md.get("plan_state") or {})
        self.copy_btn.setVisible(not streaming and bool(record.content))
        while self.code_btns.count():
            item = self.code_btns.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not streaming:
            for i, code in enumerate(code_blocks(record.content)[:4]):
                btn = Button(
                    f"Copy code {i + 1}" if len(code_blocks(record.content)) > 1 else "Copy code",
                    "ghost",
                )
                btn.clicked.connect(lambda _=False, c=code: QGuiApplication.clipboard().setText(c))
                self.code_btns.addWidget(btn)
        bits = []
        if record.model and record.role == "assistant":
            bits.append(record.model)
        if md.get("tokens_per_second"):
            bits.append(f"{md['tokens_per_second']} tokens/s")
        if md.get("first_token_ms"):
            bits.append(f"first words in {md['first_token_ms'] / 1000:.1f} s")
        if md.get("truncated"):
            bits.append("cut off at the length limit")
        self.meta.setText(" · ".join(bits) if not streaming else "")
        self.meta.setToolTip(self.meta.text())
        if self.compact:
            self.copy_btn.setToolTip(" · ".join(bits))
        while self.error_box.count():
            item = self.error_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if record.status == "error":
            err = md.get("error") or {}
            text = err.get("message", "The answer failed.")
            if err.get("hint"):
                text += f" {err['hint']}"
            action = (
                ("Open Models", self.open_models.emit)
                if err.get("code") in ("E_UNAVAILABLE", "E_NOT_FOUND", "E_RESOURCE_LIMIT")
                else (None, None)
            )
            banner = Banner(
                text, "danger", action_text=action[0], on_action=action[1], dismissible=False
            )
            self.error_box.addWidget(banner)

    def set_last(self, is_last: bool) -> None:
        if self.record.role == "assistant":
            self.regen_btn.setVisible(is_last and self.record.status != "streaming")
        else:
            self.edit_btn.setVisible(is_last)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.record.content)


class ConversationView(QWidget):
    """Messages + composer for one conversation. ``conversation_id`` None = a new chat that is
    created on the first message."""

    conversation_changed = Signal(object)  # str | None
    voice_turn = None  # callback(TurnStarted) for the next send (voice transcript)

    def __init__(self, ctx: UiContext, *, compact: bool = False) -> None:
        super().__init__()
        self.ctx = ctx
        self.compact = compact
        self.conversation_id: str | None = None
        ctx.extras.setdefault("chat_views", []).append(self)  # approvals shown inline
        self.widgets: dict[str, MessageWidget] = {}
        self.order: list[str] = []
        self._streaming_id: str | None = None
        self._plan_running: str | None = None  # plan message whose run is in progress
        self._pinned_to_bottom = True

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(t.SPACE_2)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        hl = QHBoxLayout(holder)
        pad = t.SPACE_2 if compact else t.SPACE_8
        hl.setContentsMargins(pad, t.SPACE_4, pad, t.SPACE_4)
        column = QWidget()
        column.setMaximumWidth(t.CONTENT_MAX_WIDTH)
        hl.addWidget(column, 1)
        self.list_layout = QVBoxLayout(column)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(t.SPACE_4)
        self.list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.empty = self._build_empty()
        self.list_layout.addWidget(self.empty)
        self.scroll.setWidget(holder)
        lay.addWidget(self.scroll, 1)
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(self._on_range_changed)
        bar.valueChanged.connect(self._on_scrolled)

        self.composer = Composer(compact=compact)
        cw = QWidget()
        cl = QVBoxLayout(cw)
        cl.setContentsMargins(pad, 0, pad, t.SPACE_2 if compact else t.SPACE_5)
        cl.addWidget(self.composer)
        lay.addWidget(cw)
        self.composer.submitted.connect(self.send)
        self.composer.stop_requested.connect(self.stop)
        self.composer.typing.connect(self._prewarm)
        self.composer.profile_changed.connect(self._set_profile)

        ctx.bridge.event.connect(self._on_event)
        cap = ctx.services.capabilities.get("chat")
        self._apply_capability(cap)
        self._refresh_profiles()

    # -- empty state -------------------------------------------------------------------------
    def _build_empty(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, t.SPACE_6 if not self.compact else t.SPACE_2, 0, 0)
        lay.setSpacing(t.SPACE_3)
        lay.addWidget(Label("What can I help with?", "title" if not self.compact else "heading"))
        lay.addWidget(
            Label(
                "Ask anything. Answers come from a model running on this laptop: nothing "
                "leaves it. You can attach files, images and screenshots.",
                "secondary",
            )
        )
        examples = [
            "Explain what a CPU does in simple terms",
            "Write a polite email declining a meeting on Friday",
            "Make a 30-minute study plan for Python decorators",
            "What are 3 ways to speed up a slow laptop?",
        ]
        for text in examples[: 2 if self.compact else 4]:
            btn = Button(text, "secondary")
            btn.setToolTip("Send this example")
            btn.clicked.connect(lambda _=False, q=text: self.send(q, []))
            lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.empty_examples = box.findChildren(Button)
        return box

    # -- loading ---------------------------------------------------------------------------
    def set_conversation(self, cid: str | None) -> None:
        if cid == self.conversation_id and (cid is None or self.order):
            return
        self.conversation_id = cid
        self._clear()
        self.composer.set_streaming(False)
        self._streaming_id = None
        if cid is None:
            self._refresh_profiles()
            return
        chat = self.ctx.services.chat

        async def load() -> tuple[list[MessageRecord], str, bool]:
            conv = await chat.get(cid)
            return await chat.messages(cid), conv.profile, chat.is_busy(cid)

        def done(result) -> None:
            msgs, profile, busy = result
            if self.conversation_id != cid:
                return
            for m in msgs:
                self._add(m)
            self._refresh_profiles(profile)
            self.composer.set_streaming(busy)
            self._mark_last()
            self._pinned_to_bottom = True

        self.ctx.bridge.call(
            load(),
            done,
            lambda e: self.ctx.toast("Could not open conversation", e.message, "danger"),
        )

    def _clear(self) -> None:
        for w in self.widgets.values():
            w.deleteLater()
        self.widgets.clear()
        self.order.clear()
        self.empty.show()

    def _add(self, record: MessageRecord) -> MessageWidget:
        if record.id in self.widgets:
            w = self.widgets[record.id]
            w.update_record(record)
            return w
        w = MessageWidget(record, compact=self.compact)
        w.regenerate_clicked.connect(self.regenerate)
        w.approval_decided.connect(self._answer_approval)
        w.undo_requested.connect(self._undo)
        w.edit_clicked.connect(self._edit)
        w.open_models.connect(lambda: self.ctx.signals.navigate.emit("models"))
        w.memory_action.connect(self._memory_action)
        w.memory_cards_added.connect(self._check_memory_cards)
        w.plan_action.connect(self._plan_action)
        self.widgets[record.id] = w
        self.order.append(record.id)
        self.list_layout.addWidget(w)
        self.empty.hide()
        if record.role == "assistant" and record.status == "streaming":
            self._streaming_id = record.id
            self.composer.set_streaming(True)
        if (record.metadata.get("plan_state") or {}).get("status") == "running":
            self._plan_running = record.id  # reopened chat with a plan still running
        return w

    def _mark_last(self) -> None:
        last_user = next(
            (i for i in reversed(self.order) if self.widgets[i].record.role == "user"), None
        )
        last_asst = next(
            (i for i in reversed(self.order) if self.widgets[i].record.role == "assistant"), None
        )
        for mid, w in self.widgets.items():
            w.set_last(mid in (last_user, last_asst) and not self.composer.streaming)

    # -- events -------------------------------------------------------------------------------
    def _on_event(self, ev: Event) -> None:
        p: dict[str, Any] = ev.payload
        if ev.topic.startswith(("tool.", "approval.")):
            self._on_action_event(ev.topic, p)
            return
        if ev.topic == "capability.changed" and p.get("id") == "chat":
            self._apply_capability(Capability.model_validate(p))
            return
        if ev.topic == "model.status":
            self._refresh_profiles()
            return
        if ev.topic == "chat.conversation.deleted" and p.get("id") == self.conversation_id:
            self.set_conversation(None)
            self.conversation_changed.emit(None)
            return
        if p.get("conversation_id") != self.conversation_id or self.conversation_id is None:
            return
        if ev.topic == "agent.plan.updated":
            w = self.widgets.get(p.get("message_id", ""))
            status = (p.get("state") or {}).get("status")
            if status == "running":
                self._plan_running = p["message_id"]
            elif self._plan_running == p.get("message_id"):
                self._plan_running = None
            if w is not None and p.get("plan"):
                w.apply_plan(p["plan"], p.get("state") or {})
            return
        if ev.topic == "chat.message.created":
            self._add(MessageRecord.model_validate(p))
            self._mark_last()
        elif ev.topic == "chat.token":
            w = self.widgets.get(p["message_id"])
            if w is not None:
                w.append(p["delta"])
        elif ev.topic == "chat.message.completed":
            record = MessageRecord.model_validate(p)
            self._add(record)
            if record.id == self._streaming_id:
                self._streaming_id = None
                self.composer.set_streaming(False)
            self._mark_last()

    # -- actions (tools) ----------------------------------------------------------------------
    def shows_inline(self, conversation_id: str | None) -> bool:
        """Whether this view is on screen showing that conversation (approvals go inline)."""
        win = self.window()
        return (
            conversation_id is not None
            and conversation_id == self.conversation_id
            and self.isVisible()
            and not win.isMinimized()
        )

    def _streaming_widget(self) -> MessageWidget | None:
        return self.widgets.get(self._streaming_id) if self._streaming_id else None

    def _plan_widget(self) -> MessageWidget | None:
        """While a plan runs, its tool cards and approvals appear on the plan's message."""
        return self.widgets.get(self._plan_running) if self._plan_running else None

    # -- plans (Phase 14) -------------------------------------------------------------------------
    def _plan_action(self, mid: str, action: str, keep) -> None:
        orc = getattr(self.ctx.services, "agents", None)
        w = self.widgets.get(mid)
        if orc is None or w is None:
            return

        def failed(e) -> None:
            self.ctx.toast("Plan", e.message, "warning")
            if w.plan_card is not None:
                w.plan_card.update_state(w.plan_card.state)

        if action == "run":
            self.ctx.bridge.call(orc.run_plan(mid, keep), lambda _r: None, failed)
        elif action == "cancel":
            self.ctx.bridge.call(orc.cancel(mid), lambda _r: None, failed)
        elif action in ("retry", "skip"):
            self.ctx.bridge.call(orc.step_action(mid, action), lambda _r: None, failed)
        elif action == "trace":
            run_id = (w.plan_card.state if w.plan_card else {}).get("run_id")
            if run_id:
                self.show_trace(run_id)

    def show_trace(self, run_id: str) -> None:
        from jarvis.agents.trace import load_trace
        from jarvis.ui.components.trace_view import TraceDialog

        def show(events) -> None:
            TraceDialog(events, "Plan trace", self).exec()

        self.ctx.bridge.call(load_trace(self.ctx.services.tasks, run_id), show,
                             lambda e: self.ctx.toast("Trace", e.message, "warning"))  # fmt: skip

    def _on_action_event(self, topic: str, p: dict[str, Any]) -> None:
        if topic == "approval.resolved":
            for w in self.widgets.values():
                for card in getattr(w, "action_cards", {}).values():
                    if card.approval_id == p.get("id"):
                        card.clear_approval()
            return
        if p.get("conversation_id") != self.conversation_id or self.conversation_id is None:
            return
        w = self._streaming_widget() or self._plan_widget()
        if w is None or not hasattr(w, "action_card"):
            return
        if topic == "tool.started":
            w.action_card(p["call_id"], p.get("title", p["tool"]), p["tool"])
        elif topic == "tool.completed":
            card = w.action_card(p["call_id"], p.get("title", p["tool"]), p["tool"])
            card.set_status(p["status"], p.get("decision"), p.get("error"), p.get("undo_id"))
            card.set_files(p.get("inputs") or [], p.get("outputs") or [], p.get("meta") or [])
        elif topic == "tool.progress":
            card = w.action_cards.get(p.get("call_id", "")) if hasattr(w, "action_cards") else None
            if card is not None:
                card.set_progress(p.get("fraction"), p.get("message"))
        elif topic == "approval.requested" and self.shows_inline(p.get("conversation_id")):
            req = ApprovalRequest.model_validate(p)
            w.action_card(req.call_id, req.title, req.tool).show_approval(req)

    # -- memory cards (Phase 8) ----------------------------------------------------------------
    def _check_memory_cards(self, cards: list) -> None:
        """Show what already happened to each card (e.g. accepted earlier, forgotten since)."""
        mem = getattr(self.ctx.services, "memory", None)
        if mem is None:
            return

        async def states() -> list[str]:
            out = []
            for card in cards:
                try:
                    if card.suggestion:
                        s = await mem.get_suggestion(card.item["id"])
                        out.append(s.status)
                        if s.memory_id:
                            card.item = {**card.item, "memory_id": s.memory_id}
                    else:
                        await mem.get(card.item["id"])
                        out.append("saved")
                except Exception:
                    out.append("missing" if not card.suggestion else "rejected")
            return out

        def show(result: list[str]) -> None:
            for card, state in zip(cards, result, strict=False):
                card.set_state(state)

        self.ctx.bridge.call(states(), show)

    def _memory_action(self, card, action: str) -> None:
        from jarvis.ui.components.memory_item import MemoryDialog

        mem = self.ctx.services.memory
        item = card.item
        failed = lambda e: self.ctx.toast("Memory not changed", e.message, "warning")  # noqa: E731
        if action == "accept":
            self.ctx.bridge.call(mem.accept(item["id"]), lambda m: self._accepted(card, m), failed)
        elif action == "reject":
            self.ctx.bridge.call(mem.reject(item["id"]), lambda _r: card.set_state("rejected"),
                                 failed)  # fmt: skip
        elif action == "forget":
            mid = item.get("memory_id", item["id"])
            self.ctx.bridge.call(mem.delete(mid), lambda _r: card.set_state("forgotten"), failed)
        elif action == "edit":
            dlg = MemoryDialog(
                "Edit before remembering" if card.suggestion else "Edit memory",
                initial=item, confirm_text="Remember" if card.suggestion else "Save", parent=self,
            )  # fmt: skip
            if not dlg.exec():
                return
            values = dlg.values()
            if card.suggestion:
                self.ctx.bridge.call(mem.accept(item["id"], values),
                                     lambda m: self._accepted(card, m), failed)  # fmt: skip
            else:
                mid = item.get("memory_id", item["id"])

                def saved(m) -> None:
                    card.item = {**card.item, **m.model_dump(mode="json"), "memory_id": m.id}
                    card.refresh()

                self.ctx.bridge.call(mem.update(mid, values), saved, failed)

    def _accepted(self, card, m) -> None:
        card.item = {**card.item, "content": m.content, "kind": m.kind.value, "memory_id": m.id}
        card.refresh()
        card.set_state("accepted")
        self.ctx.toast("Remembered", m.title, "success")

    def _answer_approval(self, approval_id: str, decision: str) -> None:
        self.ctx.bridge.call(self.ctx.services.security.answer(approval_id, decision))

    def _undo(self, undo_id: str) -> None:
        call = ToolCall(tool="fs.undo", args={"undo_id": undo_id})
        ctx = ExecutionContext(agent_id="user", user_intent="Undo from the chat")

        def done(result) -> None:
            if result.status == "ok":
                out = result.output or {}
                msg = f"{out.get('reverted', 0)} item(s) put back"
                if out.get("skipped"):
                    msg += f", {len(out['skipped'])} skipped"
                self.ctx.toast("Undone", msg, "success")
            else:
                err = result.error.message if result.error else result.status
                self.ctx.toast("Could not undo", err, "warning")

        self.ctx.bridge.call(self.ctx.services.executor.execute(call, ctx), done)

    def _apply_capability(self, cap: Capability | None) -> None:
        usable = cap is not None and cap.usable
        self.composer.set_available(usable, CHAT_UNAVAILABLE if not usable else "")
        for b in getattr(self, "empty_examples", []):
            b.setEnabled(usable)

    def _refresh_profiles(self, current: str | None = None) -> None:
        profiles = self.ctx.settings.models.profiles.model_dump()
        current = current or self.ctx.settings.chat.default_profile
        self.composer.set_profiles(profiles, current)

    # -- scrolling --------------------------------------------------------------------------------
    def _on_scrolled(self, value: int) -> None:
        bar = self.scroll.verticalScrollBar()
        self._pinned_to_bottom = value >= bar.maximum() - 40

    def _on_range_changed(self, _min: int, maximum: int) -> None:
        if self._pinned_to_bottom:
            self.scroll.verticalScrollBar().setValue(maximum)

    # -- actions ----------------------------------------------------------------------
    def send(self, text: str, files: list, on_started=None) -> None:
        """Send a message. A new chat is created first so this view follows the conversation
        before any of its events (including the first streamed words) arrive. ``on_started``
        (or a pending voice turn) receives the TurnStarted."""
        chat = self.ctx.services.chat
        self._pinned_to_bottom = True
        if on_started is None and self.voice_turn is not None:
            on_started, self.voice_turn = self.voice_turn, None

        def failed(err) -> None:
            if err.code is ErrorCode.CANCELLED:  # JARVIS is closing; nothing to tell
                return
            self.ctx.toast("Message not sent", f"{err.message} {err.hint or ''}".strip(), "danger")
            if text and not self.composer.input.toPlainText():
                self.composer.input.setPlainText(text)

        def do_send(cid: str) -> None:
            self.ctx.bridge.call(chat.send(cid, text, files), on_started, failed)

        if self.conversation_id is None:

            def created(conv) -> None:
                self.conversation_id = conv.id
                self._clear()
                self.conversation_changed.emit(conv.id)
                do_send(conv.id)

            self.ctx.bridge.call(chat.create(), created, failed)
        else:
            do_send(self.conversation_id)

    def stop(self) -> None:
        if self.conversation_id:
            self.ctx.bridge.call(self.ctx.services.chat.stop(self.conversation_id))

    def regenerate(self) -> None:
        if self.conversation_id:
            cid = self.conversation_id
            old = self.order[-1] if self.order else None

            def done(_r) -> None:
                if old and old in self.widgets and self.widgets[old].record.role == "assistant":
                    self.widgets.pop(old).deleteLater()
                    self.order.remove(old)

            self.ctx.bridge.call(
                self.ctx.services.chat.regenerate(cid), done,
                lambda e: self.ctx.toast("Could not regenerate", e.message, "danger"),
            )  # fmt: skip

    def _edit(self, original: str) -> None:
        from PySide6.QtWidgets import QInputDialog

        text, ok = QInputDialog.getMultiLineText(self, "Edit message", "Your message:", original)
        if not ok or not text.strip() or not self.conversation_id:
            return
        cid = self.conversation_id

        def done(_r) -> None:
            self.conversation_id = None
            self.set_conversation(cid)  # superseded messages disappear

        self.ctx.bridge.call(
            self.ctx.services.chat.edit_last(cid, text), done,
            lambda e: self.ctx.toast("Could not edit", e.message, "danger"),
        )  # fmt: skip

    def _prewarm(self) -> None:
        self.ctx.bridge.call(self.ctx.services.chat.prewarm(self.conversation_id))

    def _set_profile(self, profile: str) -> None:
        if not self.conversation_id:
            self.ctx.update_settings({"chat": {"default_profile": profile}})
            self._refresh_profiles(profile)
            return
        self.ctx.bridge.call(
            self.ctx.services.chat.set_profile(self.conversation_id, profile),
            lambda conv: self._refresh_profiles(conv.profile),
            lambda e: self.ctx.toast("Could not switch model", e.message, "danger"),
        )

    def focus_input(self) -> None:
        self.composer.focus_input()
