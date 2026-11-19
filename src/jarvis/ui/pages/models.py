"""Models page (FR-BRN-010, docs/13 §4.6): engine status, profiles, catalog with
download/cancel/benchmark/delete. Every value shown comes from the ModelManager's real state."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QProgressBar, QVBoxLayout

from jarvis.brain.model_manager import EngineState, ModelView
from jarvis.contracts.events import Event
from jarvis.contracts.llm import PROFILES
from jarvis.contracts.tasks import TaskSnapshot, TaskState
from jarvis.ui.components.basic import Button, Card, Label, Select
from jarvis.ui.components.feedback import ConfirmDialog, StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase, human_bytes
from jarvis.ui.theme import tokens as t

INSTALL_COMMAND = "winget install --id Ollama.Ollama -e"
PROFILE_HELP = {
    "fast": "Quick, light jobs (titles, routing).",
    "balanced": "Everyday chat and tools. Required for chat.",
    "quality": "Better answers, slower. Use with other apps closed.",
    "vision": "Understanding images and the screen (phase 10).",
    "embedding": "Semantic memory search (only if enabled, phase 8).",
}
FIT_PILL = {
    "good": ("Good fit", "success"),
    "slow": ("Slow on this laptop", "warning"),
    "too_large": ("Too large for this laptop", "danger"),
}
HEALTH_PILL = {
    "running": ("Running", "success"),
    "starting": ("Starting…", "info"),
    "stopped": ("Stopped", "warning"),
    "not_installed": ("Not installed", "warning"),
    "error": ("Error", "danger"),
}


class ModelCard(Card):
    def __init__(self, page: ModelsPage, view: ModelView) -> None:
        super().__init__()
        self.page = page
        self.tag = view.tag
        head = QHBoxLayout()
        head.setSpacing(t.SPACE_2)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = Label(view.title, "heading")
        col.addWidget(self.title)
        self.tag_label = Label(view.tag, "mono")
        col.addWidget(self.tag_label)
        head.addLayout(col, 1)
        self.status = StatusPill()
        head.addWidget(self.status, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(head)

        pills = QHBoxLayout()
        pills.setSpacing(t.SPACE_2)
        self.license_pill = StatusPill()
        self.fit_pill = StatusPill()
        self.rec_pill = StatusPill("Recommended", "info")
        for p in (self.license_pill, self.fit_pill, self.rec_pill):
            pills.addWidget(p)
        pills.addStretch(1)
        self.body.addLayout(pills)
        self.meta = Label("", "secondary")
        self.body.addWidget(self.meta)
        self.notes = Label("", "muted")
        self.body.addWidget(self.notes)
        self.bench = Label("", "mono")
        self.body.addWidget(self.bench)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress_msg = Label("", "muted")
        self.body.addWidget(self.progress)
        self.body.addWidget(self.progress_msg)

        actions = QHBoxLayout()
        actions.setSpacing(t.SPACE_2)
        self.download_btn = Button(
            "Download",
            "primary",
            icon_name="send",
            on_click=lambda: page.confirm_download(self.view),
        )
        self.cancel_btn = Button(
            "Cancel download", "secondary", on_click=lambda: page.cancel_download(self.tag)
        )
        self.bench_btn = Button(
            "Benchmark", "secondary", icon_name="monitor", on_click=lambda: page.benchmark(self.tag)
        )
        self.delete_btn = Button(
            "Delete", "danger", on_click=lambda: page.confirm_delete(self.view)
        )
        for b in (self.download_btn, self.cancel_btn, self.bench_btn, self.delete_btn):
            actions.addWidget(b)
        actions.addStretch(1)
        self.body.addLayout(actions)
        self.download_task: str | None = None
        self.update_view(view)

    def update_view(
        self, view: ModelView, *, engine_running: bool = True, downloading: str | None = None
    ) -> None:
        self.view = view
        if view.loaded:
            self.status.set_status("Loaded in memory", "success")
        elif view.installed:
            self.status.set_status("Installed", "success")
        elif self.download_task:
            self.status.set_status("Downloading", "info")
        else:
            self.status.set_status("Not installed", "neutral")
        if view.license:
            tone = {"open": "neutral", "custom": "warning", "non_commercial": "danger"}.get(
                view.license_kind or "", "neutral"
            )
            self.license_pill.set_status(view.license, tone, "License shipped with the model")  # type: ignore[arg-type]
        self.license_pill.setVisible(bool(view.license))
        if view.fit:
            text, tone = FIT_PILL[view.fit]
            self.fit_pill.set_status(text, tone)  # type: ignore[arg-type]
        self.fit_pill.setVisible(bool(view.fit))
        self.rec_pill.setVisible(view.recommended and not view.installed)
        parts = [f"{human_bytes(view.size_bytes)} download" if view.size_bytes else ""]
        if view.ram_mb:
            parts.append(f"~{view.ram_mb / 1024:.1f} GB RAM (estimate)")
        if view.params:
            parts.append(view.params)
        if view.assigned_profiles:
            parts.append("used for: " + ", ".join(p.capitalize() for p in view.assigned_profiles))
        self.meta.setText(" · ".join(p for p in parts if p))
        self.notes.setText(view.notes)
        self.notes.setVisible(bool(view.notes))
        b = view.benchmark
        if b:
            self.bench.setText(
                f"Measured {b.measured_at.astimezone():%d %b %H:%M}: "
                f"{b.tokens_per_second:.1f} tokens/s · "
                f"first token {b.first_token_ms / 1000:.1f} s · load {b.load_ms / 1000:.1f} s"
                + (f" · peak {b.peak_rss_mb / 1024:.1f} GB" if b.peak_rss_mb else "")
            )
        self.bench.setVisible(bool(b))
        # Events can arrive in either order; an installed model never shows download progress.
        active = self.download_task is not None and not view.installed
        self.progress.setVisible(active)
        self.progress_msg.setVisible(active)
        self.download_btn.setVisible(view.in_catalog and not view.installed and not active)
        self.download_btn.setEnabled(engine_running and downloading is None)
        self.download_btn.setToolTip("" if engine_running else "Start the AI engine first")
        self.cancel_btn.setVisible(active)
        self.bench_btn.setVisible(view.installed and "embedding" not in view.capabilities)
        self.delete_btn.setVisible(view.installed)

    def set_task(self, snap: TaskSnapshot) -> None:
        if snap.status in (
            TaskState.QUEUED,
            TaskState.RUNNING,
            TaskState.PENDING,
            TaskState.CANCELLING,
        ):
            self.download_task = snap.id
            if snap.progress is None:
                self.progress.setRange(0, 0)
            else:
                self.progress.setRange(0, 1000)
                self.progress.setValue(int(snap.progress * 1000))
            self.progress_msg.setText(snap.progress_message or "")
        else:
            self.download_task = None
        self.update_view(self.view, engine_running=True)


class ModelsPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__(
            "Models",
            "The local AI engine and the models JARVIS can use. Everything runs on this laptop.",
        )
        self.ctx = ctx
        self.state: EngineState | None = None
        self.cards: dict[str, ModelCard] = {}

        # engine card
        engine = Card()
        row = QHBoxLayout()
        col = QVBoxLayout()
        col.addWidget(Label("AI engine (Ollama)", "heading"))
        self.engine_detail = Label("Checking…", "secondary")
        col.addWidget(self.engine_detail)
        row.addLayout(col, 1)
        self.engine_pill = StatusPill("Checking…", "neutral")
        row.addWidget(self.engine_pill, 0, Qt.AlignmentFlag.AlignTop)
        engine.body.addLayout(row)
        self.engine_meta = Label("", "muted")
        engine.body.addWidget(self.engine_meta)
        btns = QHBoxLayout()
        self.start_btn = Button(
            "Start engine", "primary", icon_name="power", on_click=self.start_engine
        )
        self.copy_btn = Button("Copy install command", "secondary", on_click=self.copy_install)
        self.refresh_btn = Button("Refresh", "ghost", icon_name="refresh", on_click=self.refresh)
        for b in (self.start_btn, self.copy_btn, self.refresh_btn):
            btns.addWidget(b)
        btns.addStretch(1)
        engine.body.addLayout(btns)
        self.body.addWidget(engine)

        # profiles card
        prof = Card()
        prof.body.addWidget(Label("Profiles", "heading"))
        prof.body.addWidget(
            Label("Which installed model JARVIS uses for each kind of work.", "secondary")
        )
        self.profile_grid = QGridLayout()
        self.profile_grid.setHorizontalSpacing(t.SPACE_4)
        self.profile_grid.setVerticalSpacing(t.SPACE_2)
        self.profile_selects: dict[str, Select] = {}
        for i, p in enumerate(PROFILES):
            self.profile_grid.addWidget(Label(p.capitalize()), i, 0)
            self.profile_grid.addWidget(Label(PROFILE_HELP[p], "muted"), i, 1)
            sel = Select([("", "— none —")])
            sel.setAccessibleName(f"{p} profile model")
            sel.setMinimumWidth(220)
            sel.activated.connect(lambda _i, prof_name=p: self.set_profile(prof_name))
            self.profile_selects[p] = sel
            self.profile_grid.addWidget(sel, i, 2)
        self.profile_grid.setColumnStretch(1, 1)
        prof.body.addLayout(self.profile_grid)
        self.body.addWidget(prof)

        self.catalog_title = Label("Available models", "heading")
        self.body.addWidget(self.catalog_title)
        self.body.addWidget(
            Label(
                "Sizes and licenses come from the Ollama registry; RAM is an estimate until you "
                "run a benchmark. Only one download runs at a time; a cancelled download resumes "
                "later.",
                "muted",
            )
        )
        self.catalog_box = QVBoxLayout()
        self.catalog_box.setSpacing(t.SPACE_3)
        self.body.addLayout(self.catalog_box)

        ctx.bridge.event.connect(self._on_event)
        self.refresh()

    # -- data ---------------------------------------------------------------------------
    def refresh(self) -> None:
        self.refresh_btn.set_busy(True, "Refreshing…")

        def done(state: EngineState) -> None:
            self.refresh_btn.set_busy(False)
            self.apply_state(state)

        def failed(err) -> None:
            self.refresh_btn.set_busy(False)
            self.engine_detail.setText(err.message)

        self.ctx.bridge.call(self.ctx.services.models.refresh(), done, failed)

    def apply_state(self, state: EngineState) -> None:
        self.state = state
        h = state.health
        text, tone = HEALTH_PILL[h.status]
        self.engine_pill.set_status(text, tone)  # type: ignore[arg-type]
        if h.status == "running":
            who = "started by JARVIS" if h.managed else "already running (Ollama app)"
            self.engine_detail.setText(f"Ollama {h.version or ''} is {who}.")
        else:
            self.engine_detail.setText(h.detail or text)
        self.engine_meta.setText(
            f"Models folder: {state.models_dir or 'set in the Ollama app'} · Memory: "
            f"{state.available_ram_mb / 1024:.1f} GB free of "
            f"{state.total_ram_mb / 1024:.1f} GB"
        )
        self.start_btn.setVisible(h.status in ("stopped", "error"))
        self.copy_btn.setVisible(h.status == "not_installed")
        running = h.status == "running"
        installed = [m for m in state.models if m.installed]
        for p, sel in self.profile_selects.items():
            sel.blockSignals(True)
            sel.clear()
            sel.addItem("— none —", "")
            for m in installed:
                need = {"vision": "vision", "embedding": "embedding"}.get(p, "completion")
                if not m.capabilities or need in m.capabilities:
                    sel.addItem(m.tag, m.tag)
            sel.set_value(state.profiles.get(p, ""))
            sel.setEnabled(running and sel.count() > 1)
            sel.blockSignals(False)
        ordered = sorted(
            state.models,
            key=lambda m: (
                not m.installed,
                PROFILES.index(m.profile) if m.profile in PROFILES else 9,
                m.size_bytes,
            ),
        )
        for view in ordered:
            card = self.cards.get(view.tag)
            if card is None:
                card = ModelCard(self, view)
                self.cards[view.tag] = card
            self.catalog_box.addWidget(card)  # re-adding reorders
            card.update_view(view, engine_running=running, downloading=state.downloading)
        for tag in [t_ for t_ in self.cards if t_ not in {m.tag for m in state.models}]:
            self.cards.pop(tag).deleteLater()

    def _on_event(self, ev: Event) -> None:
        if ev.topic == "model.status":
            self.apply_state(EngineState.model_validate(ev.payload))
        elif ev.topic.startswith("task.") and ev.payload.get("kind") == "model.download":
            snap = TaskSnapshot.model_validate(ev.payload)
            card = self.cards.get(snap.input.get("tag", ""))
            if card is not None:
                card.set_task(snap)
            if ev.topic == "task.finished" and snap.status is TaskState.SUCCEEDED:
                assigned = (snap.result or {}).get("assigned_profile")
                self.ctx.toast(
                    f"{snap.input.get('tag')} downloaded",
                    f"Now used for the {assigned} profile."
                    if assigned
                    else "Assign it to a profile below.",
                    "success",
                )

    # -- actions -----------------------------------------------------------------------
    def start_engine(self) -> None:
        self.start_btn.set_busy(True, "Starting…")

        def done(state: EngineState) -> None:
            self.start_btn.set_busy(False)
            self.apply_state(state)

        def failed(err) -> None:
            self.start_btn.set_busy(False)
            self.ctx.toast(
                "Could not start the AI engine", f"{err.message} {err.hint or ''}", "danger"
            )

        self.ctx.bridge.call(self.ctx.services.models.start_engine(), done, failed)

    def copy_install(self) -> None:
        QGuiApplication.clipboard().setText(INSTALL_COMMAND)
        self.ctx.toast("Install command copied", f"Run it in a terminal: {INSTALL_COMMAND}", "info")

    def set_profile(self, profile: str) -> None:
        tag = self.profile_selects[profile].value()
        self.ctx.bridge.call(
            self.ctx.services.models.set_profile(profile, tag),  # type: ignore[arg-type]
            self.apply_state,
            lambda e: (
                self.ctx.toast("Could not change profile", e.message, "danger"),
                self.refresh(),
            ),
        )

    def confirm_download(self, view: ModelView) -> None:
        lines = [
            f"Download size: {human_bytes(view.size_bytes)}",
            f"Memory while running: about {view.ram_mb / 1024:.1f} GB (estimate)"
            if view.ram_mb
            else "",
            f"License: {view.license}",
        ]
        if view.license_kind == "custom":
            lines.append("This model has its own license terms; they allow personal use.")
        if view.fit == "too_large":
            lines.append(
                "Warning: this model is too large for this laptop's memory and may fail or "
                "freeze other apps."
            )
        elif view.fit == "slow":
            lines.append("This model will be slow here; close other apps when using it.")
        dlg = ConfirmDialog(
            f"Download {view.title}?",
            "\n".join(x for x in lines if x),
            confirm_text="Download",
            destructive=view.fit == "too_large",
            parent=self,
        )
        if dlg.exec():
            self.download(view.tag)

    def download(self, tag: str) -> None:
        def started(handle) -> None:
            card = self.cards.get(tag)
            if card is not None:
                card.set_task(handle.snapshot())

        self.ctx.bridge.call(
            self.ctx.services.models.download(tag),
            started,
            lambda e: self.ctx.toast(
                "Could not start the download", f"{e.message} {e.hint or ''}", "danger"
            ),
        )

    def cancel_download(self, tag: str) -> None:
        card = self.cards.get(tag)
        if card is None or card.download_task is None:
            return
        self.ctx.bridge.call(self.ctx.services.tasks.cancel(card.download_task))

    def benchmark(self, tag: str) -> None:
        self.ctx.toast(
            f"Benchmarking {tag}",
            "Runs in the background (about a minute). See Tasks for progress.",
            "info",
        )
        self.ctx.bridge.call(
            self.ctx.services.models.benchmark(tag),
            None,
            lambda e: self.ctx.toast("Could not start the benchmark", e.message, "danger"),
        )

    def confirm_delete(self, view: ModelView) -> None:
        used = (
            f" It is used for: {', '.join(view.assigned_profiles)}."
            if view.assigned_profiles
            else ""
        )
        dlg = ConfirmDialog(
            f"Delete {view.tag}?",
            f"This frees {human_bytes(view.size_bytes)}. You can download it again later.{used}",
            confirm_text="Delete",
            destructive=True,
            parent=self,
        )
        if dlg.exec():
            self.ctx.bridge.call(
                self.ctx.services.models.delete(view.tag),
                self.apply_state,
                lambda e: self.ctx.toast("Could not delete model", e.message, "danger"),
            )

    def on_shown(self) -> None:
        self.refresh()
