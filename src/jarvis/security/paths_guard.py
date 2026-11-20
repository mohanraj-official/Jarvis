"""PathGuard: canonicalise paths and check them against authorised locations (docs/12 §3).

Order of checks for every path argument:
1. Reject before touching the file system: empty / NUL, device paths (``\\\\.\\``, ``\\\\?\\``),
   UNC paths (``\\\\server\\share``), alternate data streams (``file.txt:stream``), relative or
   drive-relative paths (``C:foo``), ``..`` components, and components ending in a dot or space
   (Windows silently strips those, so ``C:\\Windows.`` would mean ``C:\\Windows``).
2. Canonicalise: ``os.path.realpath`` resolves junctions and symbolic links of the existing part
   of the path and returns long names; any remaining 8.3 short name (``PROGRA~1``) is expanded
   with ``GetLongPathNameW`` or rejected. The result is re-checked against rule 1 (a junction can
   point to a UNC share).
3. Sensitive locations and file names are denied first; they cannot be overridden by
   authorising a folder.
4. Authorised locations: ``read`` folders allow reading; writing or deleting needs
   ``read_write``. Comparison is case-insensitive.
"""

from __future__ import annotations

import ctypes
import fnmatch
import os
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from jarvis.contracts.policy import Workspace
from jarvis.contracts.tools import PathAccess

_DRIVE_ABS = re.compile(r"^[A-Za-z]:[\\/]")
_SHORT_NAME = re.compile(r"~\d")

Verdict = Literal["inside", "outside", "read_only", "sensitive"]


class PathRejected(ValueError):
    """The path is malformed or uses a form JARVIS never accepts."""


@dataclass(frozen=True)
class PathCheck:
    raw: str
    path: Path | None  # canonical path; None when rejected
    verdict: Verdict | Literal["rejected"]
    reason: str
    workspace: Workspace | None = None
    access: PathAccess = "read"


def _key(p: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def _under(path_key: str, root_key: str) -> bool:
    if path_key == root_key:
        return True
    root = root_key if root_key.endswith(os.sep) else root_key + os.sep
    return path_key.startswith(root)


def _long_path(p: str) -> str | None:
    if sys.platform != "win32":
        return p
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetLongPathNameW(p, buf, len(buf))
    return buf.value if 0 < n < len(buf) else None


_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)$", re.I)


def _syntax_check(s: str) -> None:
    if not s or "\x00" in s:
        raise PathRejected("Empty or invalid path.")
    if s.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./", "\\??\\")):
        raise PathRejected("Device paths (\\\\?\\, \\\\.\\) are not allowed.")
    if s.startswith(("\\\\", "//")):
        raise PathRejected("Network (UNC) paths are not allowed.")
    if not _DRIVE_ABS.match(s):
        raise PathRejected("Use a full path that starts with a drive letter, like C:\\Users\\….")
    if ":" in s[2:]:
        raise PathRejected("Alternate data streams (name:stream) are not allowed.")
    parts = [x for x in re.split(r"[\\/]+", s[3:]) if x]
    if any(x == ".." for x in parts):
        raise PathRejected("Paths containing '..' are not allowed.")
    if any(x != "." and x[-1] in ". " for x in parts):
        raise PathRejected("Path parts may not end with a dot or a space.")
    # Reserved device names (CON, NUL, COM1…, also "nul.txt") can open a device instead of a
    # file in any folder; found by fuzzing in Phase 16.
    if any(_RESERVED.match(x.split(".")[0].rstrip()) for x in parts):
        raise PathRejected("Windows device names (CON, NUL, COM1…) cannot be file names.")


def canonicalize(raw: str) -> Path:
    if not isinstance(raw, str):
        raise PathRejected("A path must be text.")
    s = raw.strip()
    _syntax_check(s)
    real = os.path.realpath(s)  # resolves junctions/symlinks of the existing prefix
    if real.startswith("\\\\?\\") and _DRIVE_ABS.match(real[4:]):
        real = real[4:]  # long-path prefix on a local drive is fine
    if _SHORT_NAME.search(real):
        expanded = _long_path(real)
        if expanded is None:
            # Short name in a part that does not exist yet: ambiguous, refuse.
            raise PathRejected(
                "8.3 short names (like PROGRA~1) are not allowed; use the full name."
            )
        real = expanded
    _syntax_check(real)  # e.g. a junction that points to a network share
    return Path(real)


class PathGuard:
    def __init__(
        self,
        sensitive_paths: Iterable[str],
        sensitive_names: Iterable[str],
        workspaces: Iterable[Workspace] = (),
        *,
        placeholders: dict[str, str] | None = None,
    ) -> None:
        self._sensitive: list[str] = []
        for pattern in sensitive_paths:
            for key, value in (placeholders or {}).items():
                pattern = pattern.replace("{" + key + "}", value)
            expanded = os.path.expandvars(pattern)
            if "%" in expanded or "{" in expanded:
                continue  # variable not set on this machine: nothing to protect there
            if "*" not in expanded and "?" not in expanded:
                expanded = os.path.realpath(expanded)
            self._sensitive.append(_key(expanded))
        self._names = [n.lower() for n in sensitive_names]
        self.workspaces: list[Workspace] = []
        self.set_workspaces(workspaces)

    def set_workspaces(self, workspaces: Iterable[Workspace]) -> None:
        # Longest root first so a nested folder's access wins over its parent's.
        self.workspaces = sorted(workspaces, key=lambda w: len(w.path), reverse=True)

    def is_sensitive(self, path: Path) -> str | None:
        key = _key(path)
        name = path.name.lower()
        for pattern in self._names:
            if fnmatch.fnmatchcase(name, pattern):
                return f"{path.name} looks like a secret or credential file"
        for pattern in self._sensitive:
            if any(ch in pattern for ch in "*?"):
                probe = Path(key)
                for candidate in (probe, *probe.parents):
                    if fnmatch.fnmatchcase(_key(candidate), pattern):
                        return "a protected system or private location"
            elif _under(key, pattern):
                return "a protected system or private location"
        return None

    def workspace_for(self, path: Path) -> Workspace | None:
        key = _key(path)
        for ws in self.workspaces:
            if _under(key, _key(ws.path)):
                return ws
        return None

    def check(self, raw: str, access: PathAccess) -> PathCheck:
        try:
            path = canonicalize(raw)
        except PathRejected as exc:
            return PathCheck(raw, None, "rejected", str(exc), access=access)
        sensitive = self.is_sensitive(path)
        if sensitive:
            return PathCheck(raw, path, "sensitive", f"{path} is {sensitive}.", access=access)
        ws = self.workspace_for(path)
        if ws is None:
            return PathCheck(
                raw, path, "outside", f"{path} is not in an authorised location.", access=access
            )
        if access != "read" and ws.access != "read_write":
            return PathCheck(
                raw, path, "read_only", f"“{ws.label}” is authorised for reading only.", ws, access
            )
        return PathCheck(raw, path, "inside", f"inside “{ws.label}”", ws, access)
