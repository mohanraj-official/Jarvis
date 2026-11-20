"""How JARVIS starts its own helper programs, in development and in the packaged build.

From a source checkout a helper is ``python -m <module>``. A PyInstaller build has no Python
command line, so each helper is its own small executable next to ``jarvis.exe``, sharing one
runtime folder (packaging/jarvis.spec). Every place that starts a helper asks here, so the two
layouts cannot drift apart.
"""

from __future__ import annotations

import sys
from pathlib import Path

# module run with ``python -m``  ->  executable in the packaged build
HELPERS: dict[str, str] = {
    "jarvis.integrations.stt_worker": "jarvis-stt.exe",
    "jarvis.security.elevation.helper": "jarvis-elevated.exe",
    "piper": "jarvis-piper.exe",
    "jarvis.core.sleeper": "jarvis-stt.exe",  # self-test child: any helper that can wait
}


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Folder of the running executable (packaged) or of the interpreter (development)."""
    return Path(sys.executable).resolve().parent


def helper_argv(module: str, *args: str, python: str | None = None) -> list[str]:
    """Command line that runs ``module`` with ``args``.

    ``python`` overrides the interpreter in development (tests point it at a missing file to
    check error handling)."""
    if frozen() and python is None:
        exe = HELPERS.get(module)
        if exe is None:
            raise ValueError(f"{module} has no packaged executable")
        argv = [str(app_dir() / exe), *args]
        if module == "jarvis.core.sleeper":
            argv = [str(app_dir() / exe), "--sleep", *args]
        return argv
    return [python or sys.executable, "-m", module, *args]
