"""Settings page (FR-UI-010): general, appearance, shortcuts, data, advanced."""

from __future__ import annotations

import asyncio
import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from jarvis import __version__
from jarvis.core import autostart
from jarvis.core.config import Settings
from jarvis.ui.components.basic import (
    Button,
    Card,
    Divider,
    KeyHint,
    Label,
    Select,
    TextField,
    Toggle,
)
from jarvis.ui.components.run_tool import RunToolPanel
from jarvis.ui.context import UiContext
from jarvis.ui.hotkey import parse_combo
from jarvis.ui.pages.common import PageBase
from jarvis.ui.theme import tokens as t


def _row(title: str, help_text: str, control: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(t.SPACE_4)
    col = QVBoxLayout()
    col.setSpacing(2)
    col.addWidget(Label(title))
    if help_text:
        col.addWidget(Label(help_text, "muted"))
    row.addLayout(col, 1)
    row.addWidget(control)
    return row


SHORTCUTS = [
    ("Show / hide floating assistant", "hotkey"),
    ("Open Assistant / Tasks / Monitor / Models", "Ctrl+1 / Ctrl+2 / Ctrl+3 / Ctrl+4"),
    ("Open Settings", "Ctrl+,"),
    ("Show keyboard shortcuts", "Ctrl+/"),
    ("Hide floating assistant", "Esc"),
]


class SettingsPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__("Settings")
        self.ctx = ctx
        s = ctx.settings

        # -- General ----------------------------------------------------------------
        general = Card()
        general.body.addWidget(Label("General", "heading"))
        self.close_to_tray = Toggle("Keep running in the tray when the window is closed")
        self.close_to_tray.setChecked(s.general.close_to_tray)
        self.close_to_tray.toggled.connect(
            lambda v: ctx.update_settings({"general": {"close_to_tray": v}})
        )
        general.body.addLayout(
            _row(
                "Keep running in the tray",
                "Closing the window hides JARVIS instead of turning it off.",
                self.close_to_tray,
            )
        )
        general.body.addWidget(Divider())
        self.autostart = Toggle("Start JARVIS when I sign in to Windows")
        self.autostart.toggled.connect(self._set_autostart)
        general.body.addLayout(
            _row(
                "Start with Windows",
                "Starts minimised to the tray. Uses your user account only (no admin).",
                self.autostart,
            )
        )
        self.body.addWidget(general)

        # -- Appearance -------------------------------------------------------------
        appearance = Card()
        appearance.body.addWidget(Label("Appearance", "heading"))
        self.theme = Select([("dark", "Dark"), ("light", "Light")])
        self.theme.set_value(s.ui.theme)
        self.theme.setAccessibleName("Theme")
        self.theme.currentIndexChanged.connect(
            lambda _i: ctx.update_settings({"ui": {"theme": self.theme.value()}})
        )
        appearance.body.addLayout(_row("Theme", "Applies immediately.", self.theme))
        self.body.addWidget(appearance)

        # -- Shortcuts --------------------------------------------------------------
        keys = Card()
        keys.body.addWidget(Label("Keyboard shortcuts", "heading"))
        self.hotkey = TextField(
            "FLOATING ASSISTANT SHORTCUT",
            placeholder="e.g. Ctrl+Alt+J",
            help_text="Works anywhere in Windows. Must include Ctrl, Alt or Win.",
        )
        self.hotkey.set_text(s.ui.hotkey_floating)
        self.hotkey.submitted.connect(lambda _t: self._apply_hotkey())
        hk_row = QHBoxLayout()
        hk_row.addWidget(self.hotkey, 1)
        self.hotkey_apply = Button("Apply", "secondary", on_click=self._apply_hotkey)
        hk_row.addWidget(self.hotkey_apply)
        keys.body.addLayout(hk_row)
        keys.body.addWidget(Divider())
        grid = QGridLayout()
        grid.setVerticalSpacing(t.SPACE_2)
        self._hotkey_hint = KeyHint(s.ui.hotkey_floating)
        for i, (label, combo) in enumerate(SHORTCUTS):
            grid.addWidget(Label(label, "secondary"), i, 0)
            grid.addWidget(self._hotkey_hint if combo == "hotkey" else KeyHint(combo), i, 1)
        grid.setColumnStretch(0, 1)
        keys.body.addLayout(grid)
        self.body.addWidget(keys)

        # -- Image tools (Phase 12) --------------------------------------------------
        images = Card()
        images.body.addWidget(Label("Image tools", "heading"))
        self.image_status = Label("", "secondary")
        self.image_status.setWordWrap(True)
        images.body.addWidget(self.image_status)
        self.image_dl = Button("Download background-removal model (179 MB)", "secondary",
                               on_click=self._download_image_models)  # fmt: skip
        images.body.addWidget(self.image_dl)
        self.comfy_status = Label("", "muted")
        self.comfy_status.setWordWrap(True)
        images.body.addWidget(self.comfy_status)
        images.body.addWidget(Button("Check for ComfyUI", "ghost", on_click=self._check_comfy))
        self.body.addWidget(images)
        self._refresh_images()

        # -- Data -------------------------------------------------------------------
        data = Card()
        data.body.addWidget(Label("Data", "heading"))
        data.body.addWidget(
            Label(
                "Everything JARVIS stores stays on this laptop. Nothing is uploaded.", "secondary"
            )
        )
        for title, path in (
            ("Data folder", ctx.paths.data),
            ("Logs folder", ctx.paths.logs),
            ("Models folder", ctx.paths.models),
        ):
            btn = Button(
                "Open", "ghost", icon_name="folder", on_click=lambda p=path: self._open_folder(p)
            )
            btn.setToolTip(f"Open {path} in File Explorer")
            data.body.addLayout(_row(title, str(path), btn))
        self.body.addWidget(data)

        # -- Advanced ---------------------------------------------------------------
        adv = Card()
        adv.body.addWidget(Label("Advanced", "heading"))
        self.log_level = Select(
            [(lv, lv.capitalize()) for lv in ("DEBUG", "INFO", "WARNING", "ERROR")]
        )
        self.log_level.set_value(s.logging.level)
        self.log_level.setAccessibleName("Log level")
        self.log_level.currentIndexChanged.connect(
            lambda _i: ctx.update_settings({"logging": {"level": self.log_level.value()}})
        )
        adv.body.addLayout(
            _row(
                "Log level",
                "Applies after restart. Message contents are never logged at INFO.",
                self.log_level,
            )
        )
        adv.body.addWidget(Divider())
        self.watchdog = Toggle("UI responsiveness watchdog")
        self.watchdog.setChecked(s.ui.stall_watchdog)
        self.watchdog.toggled.connect(lambda v: ctx.update_settings({"ui": {"stall_watchdog": v}}))
        adv.body.addLayout(
            _row(
                "UI responsiveness watchdog",
                "Logs any interface freeze longer than 150 ms (for diagnostics).",
                self.watchdog,
            )
        )
        adv.body.addWidget(Divider())
        self.dev_tools = Toggle("Developer tools")
        self.dev_tools.setChecked(s.security.developer_tools)
        self.dev_tools.toggled.connect(self._set_dev_tools)
        adv.body.addLayout(
            _row(
                "Developer tools",
                "Run any tool by hand. It goes through the same permission checks, approvals "
                "and activity log as everything else.",
                self.dev_tools,
            )
        )
        self.run_tool = RunToolPanel(ctx)
        self.run_tool.setVisible(s.security.developer_tools)
        adv.body.addWidget(self.run_tool)
        adv.body.addWidget(Divider())
        about = Label(
            f"JARVIS {__version__} · Python {sys.version.split()[0]} · {ctx.paths.mode} mode",
            "muted",
        )
        adv.body.addWidget(about)
        adv.body.addWidget(Button("About JARVIS and licences…", "ghost", icon_name="info",
                                  on_click=lambda: ctx.extras["show_about"]()))  # fmt: skip
        self.body.addWidget(adv)

        ctx.signals.settings_changed.connect(self._on_settings)
        self._load_autostart()

    # -- autostart --------------------------------------------------------------------
    def _load_autostart(self) -> None:
        def show(enabled: bool) -> None:
            self.autostart.blockSignals(True)
            self.autostart.setChecked(enabled)
            self.autostart.blockSignals(False)

        self.ctx.bridge.call(asyncio.to_thread(autostart.is_enabled), show)

    def _set_autostart(self, enabled: bool) -> None:
        def done(_r) -> None:
            self.ctx.update_settings({"general": {"start_with_windows": enabled}})
            self.ctx.toast(
                "Start with Windows " + ("enabled" if enabled else "disabled"), "", "success"
            )

        def failed(err) -> None:
            self.ctx.toast("Could not change startup setting", err.message, "danger")
            self._load_autostart()

        self.ctx.bridge.call(asyncio.to_thread(autostart.set_enabled, enabled), done, failed)

    # -- hotkey -----------------------------------------------------------------------
    def _apply_hotkey(self) -> None:
        text = self.hotkey.text().strip()
        try:
            combo = parse_combo(text)
        except ValueError as exc:
            self.hotkey.set_error(str(exc))
            return
        if self.ctx.hotkeys is None:
            self.hotkey.set_error("Global shortcuts are not available in this session.")
            return
        callback = self.ctx.extras.get("floating_hotkey_callback")
        result = self.ctx.hotkeys.register("floating", combo.text, callback)
        if not result.ok:
            self.hotkey.set_error(result.error)
            # restore the previous working shortcut
            self.ctx.hotkeys.register("floating", self.ctx.settings.ui.hotkey_floating, callback)
            return
        self.hotkey.set_error(None)
        self.hotkey.set_text(result.combo)
        self.ctx.update_settings({"ui": {"hotkey_floating": result.combo}})
        self.ctx.toast(
            "Shortcut updated",
            f"Press {result.combo} anywhere to open the floating assistant.",
            "success",
        )

    def _set_dev_tools(self, enabled: bool) -> None:
        self.run_tool.setVisible(enabled)
        self.ctx.update_settings({"security": {"developer_tools": enabled}})

    def _on_settings(self, settings: Settings, changed: set[str]) -> None:
        if "ui.hotkey_floating" in changed:
            self._hotkey_hint.set_combo(settings.ui.hotkey_floating)

    @staticmethod
    def _open_folder(path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    # -- image tools ---------------------------------------------------------------------
    def _refresh_images(self) -> None:
        st = self.ctx.services.image_assets.status().get("bg_removal", {})
        if st.get("installed"):
            self.image_status.setText(
                "Background removal is installed (ISNet, Apache-2.0). Convert, resize, rotate, crop, "
                "compress, strip metadata, enhance and classic 2× enlarge need no download."
            )
        else:
            self.image_status.setText(
                "Convert, resize, rotate, crop, compress, strip metadata, enhance and classic 2× "
                "enlarge work now. Background removal needs the ISNet model (179 MB, Apache-2.0)."
            )
        self.image_dl.setVisible(not st.get("installed"))
        self._check_comfy()

    def _download_image_models(self) -> None:
        from jarvis.contracts.tasks import TaskSpec

        assets = self.ctx.services.image_assets
        spec = TaskSpec(kind="image.download", title="Download background-removal model",
                        resource_class="io", priority=40, notify="always")  # fmt: skip

        async def run(task_ctx) -> dict:
            hashes = await assets.download(["bg_removal"], task_ctx.progress)
            return {"files": len(hashes), "note": "restart JARVIS to enable the tool"}

        async def submit():
            return await self.ctx.services.tasks.submit(spec, run)

        self.ctx.bridge.call(submit(), lambda _h: self.ctx.toast(
            "Downloading", "Progress is on the Tasks page. Restart JARVIS when it is done."))  # fmt: skip

    def _check_comfy(self) -> None:
        from jarvis.integrations.comfyui import ComfyUI

        def show(stats) -> None:
            self.comfy_status.setText(
                "ComfyUI detected on this computer: image.generate can use it."
                if stats
                else "Image generation: not detected. JARVIS can use a ComfyUI that you install and "
                "run yourself (http://127.0.0.1:8188); it never installs one."
            )

        self.ctx.bridge.call(ComfyUI().detect(), show)
