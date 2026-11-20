"""ElevationClient: runs ONE allowlisted operation through the UAC helper (ADR-011, docs/12 §5).

- A random key per JARVIS session, written to a folder whose ACL allows only the current user
  (no inheritance). The folder also holds the request, the helper's signed result and the list
  of nonces already used.
- The helper starts with ``ShellExecuteExW(verb="runas")``: Windows shows a UAC prompt every
  time. Declining it → E_USER_REJECTED. JARVIS waits (in a worker thread, ≤ 11 min), then
  verifies the result's signature before trusting it.
- ``is_elevated()``: JARVIS itself must never run as administrator; the executor refuses
  level ≥ 2 tools if it does.

Threat model note: the key protects requests/results against other users, lower-integrity
processes and tampering between write and read. Malware already running as the same user
could read the folder too; it still cannot get past the UAC prompt the user sees.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import secrets
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.launch import helper_argv
from jarvis.security.elevation.protocol import ProtocolError, make_request, verify_result

ERROR_CANCELLED = 1223
WAIT_S = 660


def is_elevated() -> bool:
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _restrict_to_current_user(folder: Path) -> None:
    import ntsecuritycon as con
    import win32api
    import win32security

    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    user_sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    dacl = win32security.ACL()
    dacl.AddAccessAllowedAceEx(
        win32security.ACL_REVISION,
        con.OBJECT_INHERIT_ACE | con.CONTAINER_INHERIT_ACE,
        con.FILE_ALL_ACCESS,
        user_sid,
    )
    win32security.SetNamedSecurityInfo(
        str(folder),
        win32security.SE_FILE_OBJECT,
        win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
        None,
        None,
        dacl,
        None,
    )


def runas_launcher(folder: Path) -> int:
    """Start the helper elevated (UAC prompt) and wait; returns its exit code."""
    import win32con
    import win32event
    import win32process
    from win32com.shell import shell, shellcon

    argv = helper_argv("jarvis.security.elevation.helper", str(folder))
    try:
        info = shell.ShellExecuteEx(
            fMask=shellcon.SEE_MASK_NOCLOSEPROCESS,
            lpVerb="runas",
            lpFile=argv[0],  # absolute path: python.exe, or jarvis-elevated.exe when packaged
            lpParameters=" ".join(f'"{a}"' for a in argv[1:]),  # module/folder: no quotes inside
            nShow=win32con.SW_HIDE,
        )
    except Exception as exc:  # pywintypes.error
        if getattr(exc, "winerror", None) == ERROR_CANCELLED or (
            exc.args and exc.args[0] == ERROR_CANCELLED
        ):
            raise JarvisError.of(
                ErrorCode.USER_REJECTED, "The Windows administrator prompt was declined."
            ) from None
        raise JarvisError.of(
            ErrorCode.EXTERNAL, f"Windows could not start the administrator helper: {exc}"
        ) from None
    handle = info["hProcess"]
    if win32event.WaitForSingleObject(handle, WAIT_S * 1000) != win32event.WAIT_OBJECT_0:
        raise JarvisError.of(ErrorCode.TIMEOUT, "The administrator helper did not finish in time.")
    return win32process.GetExitCodeProcess(handle)


class ElevationClient:
    def __init__(self, base: Path, launcher: Callable[[Path], int] = runas_launcher) -> None:
        self.base = base
        self.launcher = launcher
        self._key = secrets.token_bytes(32)
        self._folder: Path | None = None
        self._lock = asyncio.Lock()

    def _session_folder(self) -> Path:
        if self._folder is None:
            folder = self.base / "elevation" / secrets.token_hex(8)
            folder.mkdir(parents=True)
            if sys.platform == "win32":
                _restrict_to_current_user(folder)
            (folder / "key.bin").write_bytes(self._key)
            self._folder = folder
        return self._folder

    async def perform(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        """One operation at a time. Raises JarvisError; returns the helper's verified result."""
        async with self._lock:
            folder = await asyncio.to_thread(self._session_folder)
            try:
                req = make_request(self._key, op, args)
            except ProtocolError as exc:
                raise JarvisError.of(ErrorCode.VALIDATION, str(exc)) from None
            result_file = folder / "result.json"
            await asyncio.to_thread(result_file.unlink, missing_ok=True)
            await asyncio.to_thread((folder / "request.json").write_text, json.dumps(req), "utf-8")
            await asyncio.to_thread(self.launcher, folder)
            try:
                data = json.loads(await asyncio.to_thread(result_file.read_text, "utf-8"))
                result = verify_result(self._key, req["nonce"], data)
            except (OSError, ValueError, ProtocolError) as exc:
                raise JarvisError.of(
                    ErrorCode.EXTERNAL, f"The administrator helper gave no valid result ({exc})."
                ) from None
            if result.get("rejected"):
                raise JarvisError.of(
                    ErrorCode.POLICY_VIOLATION, f"The helper refused: {result['rejected']}"
                )
            return result

    def close(self) -> None:
        """Remove the session folder (the key with it)."""
        if self._folder is not None:
            import shutil

            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None
