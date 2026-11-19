"""Small Windows helpers shared by the file, app and UI-automation tools.

- ``in_com_thread`` runs a blocking function in a worker thread with COM initialised (and
  uninitialised afterwards), as pywin32 shell calls and pywinauto require.
- ``recycle`` sends files to the Recycle Bin with ``SHFileOperationW`` + ``FOF_ALLOWUNDO``
  (prompt 06 §8.2), never permanently deleting.
- ``os_error`` turns OS errors into clear JarvisErrors (file in use, access denied, …).
"""

from __future__ import annotations

import asyncio
import errno
import functools
from collections.abc import Callable
from typing import Any

from jarvis.contracts.errors import ErrorCode, JarvisError

ERROR_SHARING_VIOLATION = 32
ERROR_LOCK_VIOLATION = 33
ERROR_ACCESS_DENIED = 5


RPC_E_CHANGED_MODE = -2147417850


def _with_com[T](fn: Callable[..., T], *args: Any) -> T:
    """Run ``fn`` with COM initialised on this worker thread.

    comtypes (imported by pywinauto) initialises a thread as multi-threaded on import and never
    uninitialises it; asking that thread for single-threaded mode then fails with
    RPC_E_CHANGED_MODE. Shell and UIA calls work in either mode, so an already-initialised
    thread is used as it is, and only an initialisation made here is undone here.
    """
    import pythoncom

    owned = True
    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    except pythoncom.com_error as exc:
        if exc.args and exc.args[0] == RPC_E_CHANGED_MODE:
            owned = False
        else:
            raise
    try:
        return fn(*args)
    finally:
        if owned:
            pythoncom.CoUninitialize()


async def in_com_thread[T](fn: Callable[..., T], *args: Any) -> T:
    return await asyncio.to_thread(functools.partial(_with_com, fn, *args))


def os_error(exc: OSError, path: str) -> JarvisError:
    win = getattr(exc, "winerror", None)
    if win in (ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION):
        return JarvisError.of(
            ErrorCode.CONFLICT,
            f"{path} is in use by another program.",
            hint="Close the program that has it open and try again.",
        )
    if isinstance(exc, PermissionError) or win == ERROR_ACCESS_DENIED:
        return JarvisError.of(
            ErrorCode.PERMISSION_DENIED,
            f"Windows does not allow changing {path}.",
            hint="It may be read-only, protected, or owned by another account.",
        )
    if isinstance(exc, FileNotFoundError):
        return JarvisError.of(ErrorCode.NOT_FOUND, f"{path} does not exist.")
    if isinstance(exc, FileExistsError) or exc.errno == errno.EEXIST:
        return JarvisError.of(ErrorCode.CONFLICT, f"{path} already exists.")
    return JarvisError.of(
        ErrorCode.EXTERNAL, f"Windows reported an error for {path}: {exc.strerror or exc}"
    )


def recycle(paths: list[str]) -> None:
    """Move files/folders to the Recycle Bin. Raises JarvisError if Windows refuses."""
    from win32com.shell import shell, shellcon

    flags = (
        shellcon.FOF_ALLOWUNDO
        | shellcon.FOF_NOCONFIRMATION
        | shellcon.FOF_SILENT
        | shellcon.FOF_NOERRORUI
    )
    result, aborted = shell.SHFileOperation(
        (0, shellcon.FO_DELETE, "\0".join(paths), None, flags, None, None)
    )
    if aborted:
        raise JarvisError.of(
            ErrorCode.CANCELLED, "Windows cancelled moving the files to the Recycle Bin."
        )
    if result != 0:
        raise JarvisError.of(
            ErrorCode.EXTERNAL,
            f"Windows could not move the item(s) to the Recycle Bin (code {result:#x}).",
            hint="A file may be in use, or the drive may not have a Recycle Bin.",
        )
