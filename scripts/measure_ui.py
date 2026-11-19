"""Measure desktop-app NFRs on this machine (NFR-PERF-002/003/004/005, SC-18).

Launches the real app (a window appears briefly) on a temporary data folder with a test-only
hotkey (Ctrl+Alt+Shift+F12) and close-to-tray disabled, then measures:
  - cold start: process launch -> "UI ready" log record
  - idle RSS and average CPU of the JARVIS process over 10 s
  - global hotkey -> floating window visible
  - graceful shutdown: WM_CLOSE on the main window -> process exit
Prints a JSON report.

Usage:  uv run python scripts/measure_ui.py
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import psutil
import win32con
import win32gui
import win32process

HOTKEY_VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "f12": 0x7B}


def windows_of(pids: set[int]) -> dict[str, int]:
    found: dict[str, int] = {}

    def cb(hwnd: int, _arg: object) -> bool:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid in pids:
            title = win32gui.GetWindowText(hwnd)
            if title.startswith("JARVIS"):
                found[title] = hwnd
        return True

    win32gui.EnumWindows(cb, None)
    return found


def jarvis_process(launcher: psutil.Process) -> psutil.Process:
    """The venv launcher starts the real interpreter as a child; measure that one."""
    kids = launcher.children()
    return kids[0] if kids else launcher


def main() -> int:
    home = Path(tempfile.mkdtemp(prefix="jarvis-measure-"))
    (home / "data").mkdir()
    (home / "data" / "settings.toml").write_text(
        "version = 1\n[general]\nclose_to_tray = false\n"
        '[ui]\nhotkey_floating = "Ctrl+Alt+Shift+F12"\n'
        "[security]\nlocations_onboarded = true\n",
        encoding="utf-8",
    )
    env = {**os.environ, "JARVIS_HOME": str(home)}
    env.pop("QT_QPA_PLATFORM", None)
    log_file = home / "logs" / "jarvis.log"

    t0 = time.perf_counter()
    launcher = subprocess.Popen(
        [sys.executable, "-m", "jarvis", "--instance", uuid.uuid4().hex], env=env
    )
    ready_ms = None
    ui_ready_internal = None
    while time.perf_counter() - t0 < 30:
        if log_file.exists():
            for line in log_file.read_text(encoding="utf-8").splitlines():
                rec = json.loads(line)
                if rec["msg"] == "UI ready":
                    ready_ms = (time.perf_counter() - t0) * 1000
                    ui_ready_internal = rec.get("ms")
            if ready_ms:
                break
        time.sleep(0.05)
    report: dict[str, object] = {
        "cold_start_to_ui_ready_ms": round(ready_ms or -1),
        "ui_build_ms": ui_ready_internal,
    }

    proc = jarvis_process(psutil.Process(launcher.pid))
    pids = {launcher.pid, proc.pid}
    time.sleep(5)
    proc.cpu_percent(None)
    samples = []
    for _ in range(10):
        time.sleep(1)
        samples.append(proc.cpu_percent(None) / psutil.cpu_count())
    report["idle_rss_mb"] = round(proc.memory_info().rss / 2**20, 1)
    report["idle_cpu_percent_avg"] = round(sum(samples) / len(samples), 2)
    report["threads"] = proc.num_threads()

    user32 = ctypes.windll.user32
    before = windows_of(pids)
    floating_title = next((t for t in before if "Floating" in t), None)
    t_key = time.perf_counter()
    for k in ("ctrl", "alt", "shift", "f12"):
        user32.keybd_event(HOTKEY_VK[k], 0, 0, 0)
    for k in ("f12", "shift", "alt", "ctrl"):
        user32.keybd_event(HOTKEY_VK[k], 0, 2, 0)
    latency = None
    while time.perf_counter() - t_key < 3:
        wins = windows_of(pids)
        title = floating_title or next((t for t in wins if "Floating" in t), None)
        if title and title in wins and win32gui.IsWindowVisible(wins[title]):
            latency = (time.perf_counter() - t_key) * 1000
            break
        time.sleep(0.005)
    report["hotkey_to_floating_visible_ms"] = round(latency) if latency else None

    main_hwnd = windows_of(pids).get("JARVIS")
    t_close = time.perf_counter()
    if main_hwnd:
        win32gui.PostMessage(main_hwnd, win32con.WM_CLOSE, 0, 0)
    try:
        launcher.wait(20)
        report["graceful_shutdown_ms"] = round((time.perf_counter() - t_close) * 1000)
        report["exit_code"] = launcher.returncode
    except subprocess.TimeoutExpired:
        report["graceful_shutdown_ms"] = None
        for p in [proc, psutil.Process(launcher.pid)]:
            if p.is_running():
                p.kill()
    report["children_left"] = [p for p in pids if psutil.pid_exists(p)]
    stopped = [
        json.loads(line)["msg"] for line in log_file.read_text(encoding="utf-8").splitlines()
    ]
    report["clean_stop_logged"] = "JARVIS stopped" in stopped
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
