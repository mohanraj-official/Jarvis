"""Single-instance guard (FR-FND-011).

The first JARVIS process owns a named mutex ``Local\\JARVIS-<instance>`` and serves a
named pipe that accepts exactly one message, ``focus``. A second process detects the
mutex, sends ``focus`` and exits with code 0.

Security: the pipe's DACL grants access only to the current user's SID, remote clients are
rejected, and any message other than ``focus`` is ignored.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable

import pywintypes
import win32api
import win32con
import win32event
import win32file
import win32pipe
import win32security
import winerror

log = logging.getLogger(__name__)

FOCUS_MESSAGE = b"focus"
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008


def current_user_sid() -> str:
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        return win32security.ConvertSidToStringSid(sid)
    finally:
        win32api.CloseHandle(token)


def _owner_only_security_attributes() -> pywintypes.SECURITY_ATTRIBUTES:
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    finally:
        win32api.CloseHandle(token)
    dacl = win32security.ACL()
    dacl.AddAccessAllowedAce(
        win32security.ACL_REVISION, win32con.GENERIC_READ | win32con.GENERIC_WRITE, sid
    )
    sd = win32security.SECURITY_DESCRIPTOR()
    sd.SetSecurityDescriptorDacl(True, dacl, False)
    sa = pywintypes.SECURITY_ATTRIBUTES()
    sa.SECURITY_DESCRIPTOR = sd
    return sa


class SingleInstance:
    def __init__(self, instance: str | None = None) -> None:
        name = instance or current_user_sid()
        self.mutex_name = f"Local\\JARVIS-{name}"
        self.pipe_name = f"\\\\.\\pipe\\JARVIS-{name}-focus"
        self._mutex = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._on_focus: Callable[[], None] | None = None

    def acquire(self) -> bool:
        """Return True if this process is the primary instance."""
        self._mutex = win32event.CreateMutex(None, False, self.mutex_name)
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            win32api.CloseHandle(self._mutex)
            self._mutex = None
            return False
        return True

    def notify_primary(self, timeout_ms: int = 2000) -> bool:
        """Ask the primary instance to show itself. Returns True if delivered.

        The primary may still be starting (pipe not created yet) or busy serving another
        client, so connection attempts are retried until ``timeout_ms`` elapses."""
        deadline = time.monotonic() + timeout_ms / 1000
        while True:
            try:
                win32pipe.WaitNamedPipe(self.pipe_name, 200)
                handle = win32file.CreateFile(
                    self.pipe_name, win32con.GENERIC_WRITE, 0, None, win32con.OPEN_EXISTING, 0, None
                )
                break
            except pywintypes.error as exc:
                retryable = exc.winerror in (
                    winerror.ERROR_FILE_NOT_FOUND,
                    winerror.ERROR_PIPE_BUSY,
                    winerror.ERROR_SEM_TIMEOUT,
                )
                if not retryable or time.monotonic() >= deadline:
                    log.warning("could not reach primary instance: %s", exc.strerror)
                    return False
                time.sleep(0.05)
        try:
            win32file.WriteFile(handle, FOCUS_MESSAGE)
            return True
        except pywintypes.error:
            return False
        finally:
            win32api.CloseHandle(handle)

    def serve(self, on_focus: Callable[[], None]) -> None:
        """Start the pipe server on a daemon thread (owned by this object)."""
        self._on_focus = on_focus
        self._thread = threading.Thread(
            target=self._serve_loop, name="jarvis-instance-pipe", daemon=True
        )
        self._thread.start()

    def _serve_loop(self) -> None:
        sa = _owner_only_security_attributes()
        while not self._stop.is_set():
            try:
                pipe = win32pipe.CreateNamedPipe(
                    self.pipe_name,
                    win32pipe.PIPE_ACCESS_INBOUND,
                    win32pipe.PIPE_TYPE_MESSAGE
                    | win32pipe.PIPE_READMODE_MESSAGE
                    | win32pipe.PIPE_WAIT
                    | _PIPE_REJECT_REMOTE_CLIENTS,
                    1,
                    64,
                    64,
                    0,
                    sa,
                )
            except pywintypes.error:
                log.exception("could not create instance pipe")
                return
            try:
                win32pipe.ConnectNamedPipe(pipe, None)
                if self._stop.is_set():
                    return
                _, data = win32file.ReadFile(pipe, 64)
                if data == FOCUS_MESSAGE and self._on_focus is not None:
                    try:
                        self._on_focus()
                    except Exception:
                        log.exception("focus callback failed")
            except pywintypes.error as exc:
                if exc.winerror not in (winerror.ERROR_PIPE_CONNECTED, winerror.ERROR_BROKEN_PIPE):
                    log.debug("instance pipe error: %s", exc.strerror)
            finally:
                with contextlib.suppress(pywintypes.error):
                    win32pipe.DisconnectNamedPipe(pipe)
                win32api.CloseHandle(pipe)

    def release(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            # Unblock ConnectNamedPipe by connecting once ourselves.
            with contextlib.suppress(pywintypes.error):
                handle = win32file.CreateFile(
                    self.pipe_name, win32con.GENERIC_WRITE, 0, None, win32con.OPEN_EXISTING, 0, None
                )
                win32api.CloseHandle(handle)
            self._thread.join(2.0)
        if self._mutex is not None:
            win32api.CloseHandle(self._mutex)
            self._mutex = None
