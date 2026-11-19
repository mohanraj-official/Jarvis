"""Start-with-Windows via the per-user Run key (FR-UI-013). No administrator rights needed;
only ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` value ``JARVIS`` is touched."""

from __future__ import annotations

import contextlib
import sys
import winreg
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "JARVIS"


def launch_command() -> str:
    """Command line Windows runs at sign-in: start JARVIS minimised to the tray."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    interpreter = pythonw if pythonw.exists() else exe
    return f'"{interpreter}" -m jarvis --minimized'


def is_enabled(value_name: str = VALUE_NAME, run_key: str = RUN_KEY) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, value_name)
            return True
    except FileNotFoundError:
        return False


def current_command(value_name: str = VALUE_NAME, run_key: str = RUN_KEY) -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_READ) as key:
            return str(winreg.QueryValueEx(key, value_name)[0])
    except FileNotFoundError:
        return None


def set_enabled(enabled: bool, value_name: str = VALUE_NAME, run_key: str = RUN_KEY) -> None:
    """``run_key`` is overridable so tests never touch the real Run key."""
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ
    ) as key:
        if enabled:
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, launch_command())
        else:
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, value_name)
