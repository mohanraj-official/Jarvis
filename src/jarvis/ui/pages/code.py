"""Code page (prompt 11 §9): code workspaces, overview, git status, test/lint/install runs with
a live console, proposed and applied patches (review in the diff viewer, revert), templates, and
the optional GitHub connection.

(The plan put these on a tab of the Projects page; a separate page keeps both pages simple.)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
)

from jarvis.contracts.events import Event
from jarvis.contracts.tasks import TaskSpec
from jarvis.dev.templates import TEMPLATES
from jarvis.ui.components.basic import Button, Card, Label, Select, TextField
from jarvis.ui.components.diff_view import DiffView
from jarvis.ui.components.feedback import ConfirmDialog, StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase
from jarvis.ui.theme import tokens as t

MAX_CONSOLE_LINES = 4000


class NewProjectDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New code project")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_6, t.SPACE_6, t.SPACE_6, t.SPACE_5)
        lay.addWidget(Label("New code project", "heading"))
        lay.addWidget(Label("Template", "caption"))
        self.template = Select([(k, f"{v.title} — {v.description}") for k, v in TEMPLATES.items()])
        lay.addWidget(self.template)
        self.name = TextField("Name", placeholder="e.g. notes api")
        lay.addWidget(self.name)
        lay.addWidget(Label("Create inside (a folder JARVIS may change)", "caption"))
        row = QHBoxLayout()
        self.parent_dir = TextField(placeholder="M:\\Projects")
        row.addWidget(self.parent_dir, 1)
        row.addWidget(Button("Choose…", "secondary", on_click=self._choose))
        lay.addLayout(row)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(Button("Cancel", "secondary", on_click=self.reject))
        buttons.addWidget(Button("Create", "primary", on_click=self.accept))
        lay.addLayout(buttons)

    def _choose(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Create the project inside")
        if d:
            self.parent_dir.set_text(str(Path(d)))


class CodePage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__(
            "Code", "Projects JARVIS may read and change. Every change is reviewed and backed up."
        )
        self.ctx = ctx
        self.dev = ctx.services.dev
        self._visible = False
        self._ws: list = []
        self._run_task: str | None = None

        top = Card()
        head = QHBoxLayout()
        head.addWidget(Label("Code workspaces", "heading"))
        head.addStretch(1)
        head.addWidget(Button("Add project folder…", "secondary", on_click=self.add_folder))
        head.addWidget(Button("New project…", "primary", on_click=self.new_project))
        top.body.addLayout(head)
        self.list = QListWidget()
        self.list.setMaximumHeight(130)
        self.list.currentRowChanged.connect(lambda _r: self.refresh_selected())
        top.body.addWidget(self.list)
        self.empty = Label("No code workspaces yet. Add a project folder or create one from a template.",
                           "muted")  # fmt: skip
        top.body.addWidget(self.empty)
        self.body.addWidget(top)

        info = Card()
        ih = QHBoxLayout()
        ih.addWidget(Label("Overview", "heading"))
        self.git_pill = StatusPill("", "neutral")
        ih.addWidget(self.git_pill)
        ih.addStretch(1)
        info.body.addLayout(ih)
        self.overview = Label("", "secondary")
        self.overview.setWordWrap(True)
        self.overview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.body.addWidget(self.overview)
        self.git = Label("", "body")
        self.git.setWordWrap(True)
        info.body.addWidget(self.git)
        self.body.addWidget(info)

        runs = Card()
        rh = QHBoxLayout()
        rh.addWidget(Label("Run", "heading"))
        rh.addStretch(1)
        self.run_btns: list[Button] = []
        for label, tpl in (
            ("Run tests", "pytest"),
            ("Lint", "ruff_check"),
            ("Install dependencies", "uv_sync"),
        ):
            b = Button(label, "secondary", on_click=lambda _c=False, x=tpl: self.start_run(x))
            self.run_btns.append(b)
            rh.addWidget(b)
        self.stop_btn = Button("Stop", "danger", on_click=self.stop)
        self.stop_btn.setEnabled(False)
        rh.addWidget(self.stop_btn)
        runs.body.addLayout(rh)
        self.run_status = Label("", "secondary")
        runs.body.addWidget(self.run_status)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(MAX_CONSOLE_LINES)
        mono = QFont("Cascadia Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.console.setFont(mono)
        self.console.setMinimumHeight(220)
        self.console.setAccessibleName("Command output")
        runs.body.addWidget(self.console)
        cr = QHBoxLayout()
        cr.addStretch(1)
        cr.addWidget(Button("Copy output", "ghost",
                            on_click=lambda: QGuiApplication.clipboard().setText(self.console.toPlainText())))  # fmt: skip
        runs.body.addLayout(cr)
        self.body.addWidget(runs)

        pc = Card()
        pc.body.addWidget(Label("Proposed and applied changes", "heading"))
        self.patches = QListWidget()
        self.patches.setMinimumHeight(140)
        self.patches.itemActivated.connect(self._open_patch)
        pc.body.addWidget(self.patches)
        pr = QHBoxLayout()
        pr.addStretch(1)
        pr.addWidget(
            Button(
                "Review…", "primary", on_click=lambda: self._open_patch(self.patches.currentItem())
            )
        )
        pr.addWidget(Button("Revert", "secondary", on_click=self.revert_patch))
        pc.body.addLayout(pr)
        self.body.addWidget(pc)

        gh = Card()
        gh.body.addWidget(Label("GitHub (optional)", "heading"))
        self.gh_status = Label("", "secondary")
        self.gh_status.setWordWrap(True)
        gh.body.addWidget(self.gh_status)
        gr = QHBoxLayout()
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("Paste a GitHub personal access token")
        self.token.setAccessibleName("GitHub token")
        gr.addWidget(self.token, 1)
        gr.addWidget(Button("Connect", "secondary", on_click=self.connect_github))
        gr.addWidget(Button("Disconnect", "ghost", on_click=self.disconnect_github))
        gh.body.addLayout(gr)
        self.body.addWidget(gh)

        ctx.bridge.event.connect(self._on_event)
        self.reload()

    # -- data ------------------------------------------------------------------------------
    def _fail(self, title: str):
        return lambda e: self.ctx.toast(title, f"{e.message} {e.hint or ''}".strip(), "warning")

    def current(self):
        row = self.list.currentRow()
        return self._ws[row] if 0 <= row < len(self._ws) else None

    def reload(self) -> None:
        self.ctx.bridge.call(self.dev.workspaces(), self._show_ws)
        self._show_patches()
        self.ctx.bridge.call(self._gh_state(), self._show_gh)

    def _show_ws(self, wss) -> None:
        keep = self.current().id if self.current() else None
        self._ws = list(wss)
        self.list.blockSignals(True)
        self.list.clear()
        for w in self._ws:
            self.list.addItem(f"{w.label}  ·  {w.path}")
        self.list.blockSignals(False)
        self.empty.setVisible(not self._ws)
        self.list.setVisible(bool(self._ws))  # no blank box when empty
        for b in self.run_btns:
            b.setEnabled(bool(self._ws))
        idx = next((i for i, w in enumerate(self._ws) if w.id == keep), 0 if self._ws else -1)
        self.list.setCurrentRow(idx)
        self.refresh_selected()

    def refresh_selected(self) -> None:
        ws = self.current()
        if ws is None:
            self.overview.setText("")
            self.git.setText("")
            self.git_pill.hide()
            return

        async def load() -> dict[str, Any]:
            o = await self.dev.overview(ws.id)
            root = Path(ws.path)
            git = None
            if o.git:
                try:
                    git = (await self.dev.git.status(root)).text()
                except Exception as exc:
                    git = f"Git: {getattr(getattr(exc, 'info', None), 'message', exc)}"
            return {"overview": o.text(40), "git": git}

        def show(d) -> None:
            self.overview.setText(d["overview"])
            self.git.setText(d["git"] or "Not a git repository.")
            self.git_pill.set_status(
                "git" if d["git"] else "no git", "info" if d["git"] else "neutral"
            )
            self.git_pill.show()

        self.ctx.bridge.call(load(), show, self._fail("Could not read the project"))

    def _show_patches(self) -> None:
        self.patches.clear()
        props = sorted(self.dev._proposals.values(), key=lambda p: p.id, reverse=True)
        pending = self.dev.pending()
        for p in pending + [p for p in props if p.status != "proposed"][:20]:
            if any(
                self.patches.item(i).data(Qt.ItemDataRole.UserRole) == p.id
                for i in range(self.patches.count())
            ):
                continue
            item = QListWidgetItem(
                f"[{p.status}] {p.summary} — {', '.join(f.path for f in p.files)[:120]}"
            )
            item.setData(Qt.ItemDataRole.UserRole, p.id)
            self.patches.addItem(item)

    async def _gh_state(self) -> str:
        if self.dev.github is None:
            return "GitHub support is not available."
        return "Connected (token in Windows Credential Manager)." if await self.dev.github.configured() else \
            "Not connected. Create a fine-grained token on github.com (Settings → Developer settings) and paste it here; JARVIS keeps it in Windows Credential Manager and never shows it to the model."  # fmt: skip

    def _show_gh(self, text: str) -> None:
        self.gh_status.setText(text)

    # -- actions ------------------------------------------------------------------------------
    def add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose a project folder")
        if d:
            self.ctx.bridge.call(self.dev.register(d, Path(d).name), lambda _w: self.reload(),
                                 self._fail("Folder not added"))  # fmt: skip

    def new_project(self) -> None:
        dlg = NewProjectDialog(self)
        if dlg.exec():
            self.ctx.bridge.call(
                self.dev.create_project(
                    dlg.template.value(), dlg.name.text(), dlg.parent_dir.text()
                ),
                lambda r: (self.ctx.toast("Project created", r[0].path, "success"), self.reload()),
                self._fail("Project not created"),
            )

    def start_run(self, template: str) -> None:
        ws = self.current()
        if ws is None:
            return
        spec = TaskSpec(kind="dev.run", title=f"{template} in {ws.label}", resource_class="io",
                        priority=60, notify="on_failure", input={"workspace": ws.label, "template": template})  # fmt: skip

        async def task(ctx) -> dict:
            r = await self.dev.run_command(ws.id, template, {}, ctx)
            return {"exit_code": r.exit_code, "seconds": r.seconds}

        async def submit():
            return await self.ctx.services.tasks.submit(spec, task)

        def started(handle) -> None:
            self._run_task = handle.id
            self.stop_btn.setEnabled(True)

        self.console.clear()
        self.ctx.bridge.call(submit(), started, self._fail("Not started"))

    def stop(self) -> None:
        if self._run_task:
            self.ctx.bridge.call(self.ctx.services.tasks.cancel(self._run_task))

    def _open_patch(self, item) -> None:
        if item is None:
            return
        pid = item.data(Qt.ItemDataRole.UserRole)
        prop = self.dev.proposal(pid)
        dlg = DiffView(prop, self)
        dlg.apply_requested.connect(self._apply)
        dlg.reject_requested.connect(
            lambda p: self.ctx.bridge.call(self.dev.reject(p), lambda _r: self._show_patches())
        )
        dlg.exec()

    def _apply(self, pid: str, files: list) -> None:
        self.ctx.bridge.call(self.dev.apply(pid, files), lambda done: (
            self.ctx.toast("Change applied", f"{len(done)} file(s); originals backed up", "success"),
            self._show_patches(), self.refresh_selected()), self._fail("Not applied"))  # fmt: skip

    def revert_patch(self) -> None:
        item = self.patches.currentItem()
        if item is None:
            return
        pid = item.data(Qt.ItemDataRole.UserRole)
        dlg = ConfirmDialog("Revert this change?", "The files are restored from the backup taken before it was applied.",
                            confirm_text="Revert", parent=self)  # fmt: skip
        if dlg.exec():
            self.ctx.bridge.call(self.dev.revert(pid), lambda _r: (self._show_patches(), self.refresh_selected()),
                                 self._fail("Not reverted"))  # fmt: skip

    def connect_github(self) -> None:
        token = self.token.text()
        self.token.clear()  # never kept in the widget
        if not token or self.dev.github is None:
            return
        self.ctx.bridge.call(self.dev.github.set_token(token),
                             lambda user: (self.ctx.toast("GitHub connected", f"Signed in as {user}", "success"), self.reload()),
                             self._fail("GitHub not connected"))  # fmt: skip

    def disconnect_github(self) -> None:
        if self.dev.github is not None:
            self.ctx.bridge.call(self.dev.github.clear_token(), lambda _r: self.reload())

    # -- events ---------------------------------------------------------------------------------
    def _on_event(self, ev: Event) -> None:
        p = ev.payload if isinstance(ev.payload, dict) else {}
        if ev.topic == "dev.run.output":
            for line in p.get("lines", []):
                self.console.appendPlainText(line)
        elif ev.topic == "dev.run":
            st = p.get("status")
            if st == "running":
                self.run_status.setText(f"Running {' '.join(p.get('argv', []))[:200]}")
            else:
                self.run_status.setText(
                    f"Finished: {st} (exit {p.get('exit_code')}, {p.get('seconds')} s)"
                )
                self.stop_btn.setEnabled(False)
                self._run_task = None
        elif ev.topic == "dev.patch":
            self._show_patches()
            if p.get("status") == "proposed":
                self.ctx.toast("JARVIS proposed a code change",
                               f"{p.get('summary', '')} — review it on the Code page", "info")  # fmt: skip
            if self._visible and p.get("status") in ("applied", "reverted"):
                self.refresh_selected()
        elif ev.topic == "dev.workspaces" and self._visible:
            self.reload()

    def on_shown(self) -> None:
        self._visible = True
        self.reload()

    def on_hidden(self) -> None:
        self._visible = False
