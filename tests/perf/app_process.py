"""Launch the real JARVIS desktop app as its own process for NFR measurements (prompt 17 §8.3).

A fresh temporary data folder, a test-only floating hotkey (Ctrl+Alt+Shift+F12) and
close-to-tray off, so closing the main window ends the app like "Quit" in the tray does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager, suppress
from pathlib import Path

import psutil
import win32gui
import win32process

SETTINGS = (
    "version = 1\n[general]\nclose_to_tray = false\n"
    '[ui]\nhotkey_floating = "Ctrl+Alt+Shift+F12"\n'
    "[security]\nlocations_onboarded = true\n"
)


class RunningApp:
    def __init__(self, home: Path, launcher: subprocess.Popen, t0: float) -> None:
        self.home, self.launcher, self.t0 = home, launcher, t0
        self.log_file = home / "logs" / "jarvis.log"
        self.ready_s: float | None = None

    @property
    def proc(self) -> psutil.Process:
        """The venv launcher starts the real interpreter as a child; measure that one."""
        p = psutil.Process(self.launcher.pid)
        kids = p.children()
        return kids[0] if kids else p

    @property
    def pids(self) -> set[int]:
        return {self.launcher.pid, self.proc.pid}

    def log(self) -> list[dict]:
        if not self.log_file.exists():
            return []
        out = []
        for line in self.log_file.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:  # a line being written right now
                continue
        return out

    def wait_ready(self, timeout: float = 60) -> float:
        while time.perf_counter() - self.t0 < timeout:
            if any(r.get("msg") == "UI ready" for r in self.log()):
                self.ready_s = time.perf_counter() - self.t0
                return self.ready_s
            time.sleep(0.05)
        raise AssertionError("JARVIS did not report 'UI ready'")

    def windows(self) -> dict[str, int]:
        found: dict[str, int] = {}
        pids = self.pids

        def cb(hwnd: int, _arg: object) -> bool:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in pids and win32gui.GetWindowText(hwnd).startswith("JARVIS"):
                found[win32gui.GetWindowText(hwnd)] = hwnd
            return True

        win32gui.EnumWindows(cb, None)
        return found


@contextmanager
def launch(tmp_path: Path, *extra: str):
    home = tmp_path / "jarvis-home"
    (home / "data").mkdir(parents=True)
    (home / "data" / "settings.toml").write_text(SETTINGS, encoding="utf-8")
    env = {**os.environ, "JARVIS_HOME": str(home), "PYTHONUTF8": "1"}
    env.pop("QT_QPA_PLATFORM", None)  # a real window, not offscreen
    t0 = time.perf_counter()
    launcher = subprocess.Popen(
        [sys.executable, "-m", "jarvis", "--instance", uuid.uuid4().hex, *extra], env=env
    )
    app = RunningApp(home, launcher, t0)
    try:
        yield app
    finally:
        if launcher.poll() is None:
            for p in [
                *psutil.Process(launcher.pid).children(recursive=True),
                psutil.Process(launcher.pid),
            ]:
                with suppress(psutil.Error):
                    p.kill()
            launcher.wait(10)


def session_locked() -> bool:
    """Hotkeys and window focus need an unlocked interactive desktop."""
    import ctypes

    user32 = ctypes.windll.user32
    hdesk = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not hdesk:
        return True
    ok = user32.SwitchDesktop(hdesk)
    user32.CloseDesktop(hdesk)
    return not ok
