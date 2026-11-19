"""Global hotkey parsing and a live end-to-end hotkey test; start-with-Windows registry logic."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid

import pytest

from jarvis.core import autostart
from jarvis.ui.hotkey import MOD_ALT, MOD_CONTROL, MOD_SHIFT, parse_combo

pytestmark = pytest.mark.ui


@pytest.mark.parametrize(
    "text,mods,vk,canonical",
    [
        ("Ctrl+Alt+J", MOD_CONTROL | MOD_ALT, ord("J"), "Ctrl+Alt+J"),
        ("ctrl+alt+j", MOD_CONTROL | MOD_ALT, ord("J"), "Ctrl+Alt+J"),
        ("Alt+Shift+F11", MOD_ALT | MOD_SHIFT, 0x7A, "Alt+Shift+F11"),
        ("Ctrl+Space", MOD_CONTROL, 0x20, "Ctrl+Space"),
        ("Ctrl+Alt+5", MOD_CONTROL | MOD_ALT, ord("5"), "Ctrl+Alt+5"),
    ],
)
def test_parse_valid(text: str, mods: int, vk: int, canonical: str) -> None:
    c = parse_combo(text)
    assert (c.modifiers, c.vk, c.text) == (mods, vk, canonical)


@pytest.mark.parametrize("text", ["J", "Shift+J", "Ctrl+", "Hyper+J", "Ctrl+F99", "Ctrl+ä"])
def test_parse_invalid(text: str) -> None:
    with pytest.raises(ValueError):
        parse_combo(text)


LIVE_SCRIPT = r"""
import ctypes, json, sys, time
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from jarvis.ui.hotkey import HotkeyManager
app = QApplication(sys.argv)
mgr = HotkeyManager(app)
fired = []
res = mgr.register("t", "Ctrl+Alt+Shift+F11", lambda: fired.append(time.perf_counter()))
dup = HotkeyManager(app).register("t2", "Ctrl+Alt+Shift+F11", lambda: None)
user32 = ctypes.windll.user32
KEYUP = 2
VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "f11": 0x7A}
sent = []
def press():
    sent.append(time.perf_counter())
    for k in ("ctrl", "alt", "shift", "f11"):
        user32.keybd_event(VK[k], 0, 0, 0)
    for k in ("f11", "shift", "alt", "ctrl"):
        user32.keybd_event(VK[k], 0, KEYUP, 0)
QTimer.singleShot(200, press)
QTimer.singleShot(1500, app.quit)
app.exec()
mgr.unregister_all()
latency = (fired[0] - sent[0]) * 1000 if fired and sent else None
print(json.dumps({"ok": res.ok, "dup_ok": dup.ok, "dup_error": dup.error,
                  "fired": len(fired), "latency_ms": latency}))
"""


def test_live_global_hotkey_fires_and_conflicts_are_reported(tmp_path) -> None:
    """Registers Ctrl+Alt+Shift+F11 in a separate process (real Windows platform), injects
    the key combination, and checks the callback fired. The combination is consumed by the
    registered hotkey, so no other application receives it."""
    import ctypes

    import psutil
    import win32gui
    import win32process

    locked = "Windows session is locked: injected keys cannot reach a hotkey right now"
    desk = ctypes.windll.user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not desk:
        pytest.skip(locked)  # secure desktop (Ctrl+Alt+Del, UAC prompt)
    ctypes.windll.user32.CloseDesktop(desk)
    fg = win32gui.GetForegroundWindow()
    if fg:
        pid = win32process.GetWindowThreadProcessId(fg)[1]
        if psutil.Process(pid).name().lower() == "lockapp.exe":
            pytest.skip(locked)  # the modern lock screen runs on the normal desktop
    script = tmp_path / "hotkey_live.py"
    script.write_text(LIVE_SCRIPT, encoding="utf-8")
    env = {k: v for k, v in __import__("os").environ.items() if k != "QT_QPA_PLATFORM"}
    res = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout.strip().splitlines()[-1])
    assert out["ok"] is True
    assert out["dup_ok"] is False and "already used" in out["dup_error"]
    assert out["fired"] == 1
    assert out["latency_ms"] < 300  # NFR-PERF-003 budget covers hotkey -> window


def test_autostart_round_trip_on_a_test_key() -> None:
    key = rf"Software\JARVIS-tests\{uuid.uuid4().hex}\Run"
    assert not autostart.is_enabled(run_key=key)
    autostart.set_enabled(True, run_key=key)
    assert autostart.is_enabled(run_key=key)
    cmd = autostart.current_command(run_key=key)
    assert cmd is not None and "--minimized" in cmd and "-m jarvis" in cmd
    autostart.set_enabled(False, run_key=key)
    assert not autostart.is_enabled(run_key=key)
    autostart.set_enabled(False, run_key=key)  # idempotent
    import winreg

    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key.rsplit("\\", 1)[0])
