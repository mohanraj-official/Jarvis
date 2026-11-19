"""jarvis-elevated: the separate helper started through UAC for ONE operation (ADR-011).

Usage (by JARVIS only): ``python -m jarvis.security.elevation.helper <request-folder>``

The folder (readable only by the current user) holds ``key.bin``, ``request.json`` and
``used_nonces.txt``. The helper verifies the request (protocol.verify_request), performs the
single allowed operation, writes a signed ``result.json`` and exits. It imports nothing from
JARVIS except the protocol module: no UI, no model, no network of its own (winget does its own
downloads). It may run real programs only here, outside core/procs (it is its own process).

``JARVIS_ELEVATION_DRY_RUN=1`` (tests): verify everything, then report the command it would
run instead of running it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from jarvis.security.elevation.protocol import ProtocolError, sign_result, verify_request

TIMEOUT_S = 600
OUTPUT_LIMIT = 8000


def winget_path() -> str:
    """winget's fixed location (its App Installer alias), never a PATH search: an elevated
    process must not run whatever ``winget.exe`` happens to come first on PATH."""
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    exe = Path(local) / "Microsoft" / "WindowsApps" / "winget.exe"
    if not exe.exists():
        raise FileNotFoundError("winget (App Installer) is not installed for this user")
    return str(exe)


def _winget(op: str, package_id: str) -> list[str]:
    verb = "install" if op == "winget_install" else "uninstall"
    argv = [
        winget_path(),
        verb,
        "--id",
        package_id,
        "--exact",
        "--source",
        "winget",
        "--silent",
        "--disable-interactivity",
    ]
    if verb == "install":
        # Accepted because the owner approved them in JARVIS's approval window, which states it.
        argv += ["--accept-package-agreements", "--accept-source-agreements"]
    return argv


def _service(name: str, action: str) -> dict:
    import win32serviceutil

    if action in ("stop", "restart"):
        win32serviceutil.StopService(name)
        win32serviceutil.WaitForServiceStatus(name, 1, 60)  # SERVICE_STOPPED
    if action in ("start", "restart"):
        win32serviceutil.StartService(name)
        win32serviceutil.WaitForServiceStatus(name, 4, 60)  # SERVICE_RUNNING
    return {"ok": True, "exit_code": 0, "output": f"{name}: {action} done"}


def perform(req: dict, dry_run: bool) -> dict:
    op, args = req["op"], req["args"]
    if op == "service_control":
        if dry_run:
            return {
                "ok": True,
                "exit_code": 0,
                "dry_run": True,
                "would_run": ["service", args["name"], args["action"]],
            }
        return _service(args["name"], args["action"])
    argv = _winget(op, args["package_id"])
    if dry_run:
        return {"ok": True, "exit_code": 0, "dry_run": True, "would_run": argv}
    proc = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    output = (proc.stdout + proc.stderr).strip()
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "output": output[-OUTPUT_LIMIT:],
    }


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        return 2
    folder = Path(argv[0])
    key = (folder / "key.bin").read_bytes()
    req = json.loads((folder / "request.json").read_text(encoding="utf-8"))
    nonces_file = folder / "used_nonces.txt"
    used = set(nonces_file.read_text(encoding="utf-8").split()) if nonces_file.exists() else set()
    nonce = str(req.get("nonce", ""))
    try:
        verify_request(key, req, used)
    except (ProtocolError, ValueError, TypeError, KeyError) as exc:
        result = {"ok": False, "exit_code": -1, "rejected": str(exc)}
    else:
        with nonces_file.open("a", encoding="utf-8") as fh:  # single use, even if the op fails
            fh.write(nonce + "\n")
        try:
            result = perform(req, dry_run=os.environ.get("JARVIS_ELEVATION_DRY_RUN") == "1")
        except Exception as exc:
            result = {"ok": False, "exit_code": -2, "error": f"{type(exc).__name__}: {exc}"[:500]}
    (folder / "result.json").write_text(
        json.dumps(sign_result(key, nonce, result)), encoding="utf-8"
    )
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
