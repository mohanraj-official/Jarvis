"""Global hotkeys via Win32 ``RegisterHotKey`` (ADR-013, FR-UI-005).

Hotkeys are registered for the GUI thread (``hWnd = NULL``); Windows posts ``WM_HOTKEY`` to the
thread's queue and Qt hands it to :meth:`HotkeyManager.nativeEventFilter`. No keyboard hook
is installed, so JARVIS never sees other keystrokes.
"""

from __future__ import annotations

import ctypes
import logging
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass

from PySide6.QtCore import QAbstractNativeEventFilter, QByteArray
from PySide6.QtWidgets import QApplication

log = logging.getLogger(__name__)

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT,
         "win": MOD_WIN, "meta": MOD_WIN}  # fmt: skip
_SPECIAL = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
            "backspace": 0x08, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
            "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25,
            "right": 0x27, "`": 0xC0, "/": 0xBF, ".": 0xBE, ",": 0xBC, ";": 0xBA}  # fmt: skip

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.UnregisterHotKey.restype = wintypes.BOOL


@dataclass(frozen=True)
class Combo:
    modifiers: int
    vk: int
    text: str


def parse_combo(text: str) -> Combo:
    """Parse ``Ctrl+Alt+J``-style text. At least one of Ctrl/Alt/Win is required so a hotkey can
    never swallow ordinary typing."""
    parts = [p.strip() for p in text.split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError("A shortcut needs at least one modifier and one key, e.g. Ctrl+Alt+J")
    mods = 0
    for part in parts[:-1]:
        flag = _MODS.get(part.lower())
        if flag is None:
            raise ValueError(f"Unknown modifier: {part}")
        mods |= flag
    if not mods & (MOD_CONTROL | MOD_ALT | MOD_WIN):
        raise ValueError("Use Ctrl, Alt or Win in the shortcut (Shift alone is not enough)")
    key = parts[-1]
    low = key.lower()
    if len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key.upper())
    elif low in _SPECIAL:
        vk = _SPECIAL[low]
    elif low.startswith("f") and low[1:].isdigit() and 1 <= int(low[1:]) <= 24:
        vk = 0x70 + int(low[1:]) - 1
    else:
        raise ValueError(f"Unsupported key: {key}")
    canonical = "+".join(
        [
            n
            for n, f in (
                ("Ctrl", MOD_CONTROL),
                ("Alt", MOD_ALT),
                ("Shift", MOD_SHIFT),
                ("Win", MOD_WIN),
            )
            if mods & f
        ]
        + [
            key.upper()
            if len(key) == 1
            else key.capitalize()
            if not low.startswith("f")
            else key.upper()
        ]
    )
    return Combo(mods, vk, canonical)


@dataclass(frozen=True)
class RegistrationResult:
    ok: bool
    combo: str
    error: str | None = None


class HotkeyManager(QAbstractNativeEventFilter):
    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self._app = app
        self._next_id = 0xB000
        self._by_name: dict[str, int] = {}
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._combos: dict[str, str] = {}
        app.installNativeEventFilter(self)

    def register(
        self, name: str, combo_text: str, callback: Callable[[], None]
    ) -> RegistrationResult:
        try:
            combo = parse_combo(combo_text)
        except ValueError as exc:
            return RegistrationResult(False, combo_text, str(exc))
        self.unregister(name)
        hotkey_id = self._next_id
        self._next_id += 1
        if not _user32.RegisterHotKey(None, hotkey_id, combo.modifiers | MOD_NOREPEAT, combo.vk):
            err = ctypes.get_last_error()
            msg = (
                f"{combo.text} is already used by another application or by Windows."
                if err == ERROR_HOTKEY_ALREADY_REGISTERED
                else f"Windows refused the shortcut {combo.text} (error {err})."
            )
            log.warning("hotkey registration failed: %s", msg)
            return RegistrationResult(False, combo.text, msg)
        self._by_name[name] = hotkey_id
        self._callbacks[hotkey_id] = callback
        self._combos[name] = combo.text
        log.info("hotkey registered", extra={"hotkey": name, "combo": combo.text})
        return RegistrationResult(True, combo.text)

    def unregister(self, name: str) -> None:
        hotkey_id = self._by_name.pop(name, None)
        if hotkey_id is not None:
            _user32.UnregisterHotKey(None, hotkey_id)
            self._callbacks.pop(hotkey_id, None)
            self._combos.pop(name, None)

    def unregister_all(self) -> None:
        for name in list(self._by_name):
            self.unregister(name)

    def combo_for(self, name: str) -> str | None:
        return self._combos.get(name)

    def nativeEventFilter(self, event_type: QByteArray | bytes, message: int) -> tuple[bool, int]:
        if bytes(event_type) != b"windows_generic_MSG":
            return False, 0
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_HOTKEY:
            cb = self._callbacks.get(int(msg.wParam))
            if cb is not None:
                try:
                    cb()
                except Exception:
                    log.exception("hotkey callback failed")
                return True, 0
        return False, 0
