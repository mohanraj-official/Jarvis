"""Installer test (prompt 18 §13–15): install, upgrade over an older build, smoke-test the
installed copy, uninstall; data is kept unless the user chooses otherwise.

Everything goes to a temporary folder: the program via ``/DIR``, the data via a redirected
``LOCALAPPDATA`` for the checks. The installer still registers itself in your user's
Apps list and Start menu while the test runs; the uninstall at the end removes both.

Usage:  uv run python scripts/installer_test.py build\\prev\\JARVIS-0.17.0-setup.exe build\\release\\JARVIS-1.0.0-setup.exe
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

APP_ID = "{7A8C2E4B-5D1F-4F3A-9B6E-2C0D8E1A4F57}_is1"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_ID}"
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS", "/TASKS="]


def registered() -> dict | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
            return {n: winreg.QueryValueEx(k, n)[0] for n in ("DisplayVersion", "InstallLocation")}
    except FileNotFoundError:
        return None


def install(setup: Path, target: Path, log: Path) -> int:
    return subprocess.run([str(setup), *SILENT, f"/DIR={target}", f"/LOG={log}"], check=False,
                          timeout=600).returncode  # fmt: skip


def selftest(app: Path, local: Path, tmp: Path) -> dict:
    report = tmp / f"st-{time.time_ns()}.json"
    env = {k: v for k, v in os.environ.items() if k not in ("JARVIS_HOME", "QT_QPA_PLATFORM")}
    env["LOCALAPPDATA"] = str(local)
    proc = subprocess.run([str(app / "jarvis.exe"), "--headless", "--selftest", "--report", str(report)],
                          env=env, capture_output=True, timeout=180, creationflags=0x08000000, check=False)  # fmt: skip
    data = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
    return {"exit": proc.returncode, "ok": data.get("ok"), "version": data.get("version"),
            "mode": (data.get("paths") or {}).get("mode")}  # fmt: skip


def main() -> int:
    old, new = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-install-"))
    app, local = tmp / "Programs" / "JARVIS", tmp / "localappdata"
    local.mkdir()
    r: dict = {"dir": str(tmp)}
    if registered():
        print(
            json.dumps(
                {
                    "ok": False,
                    "reason": "JARVIS is already installed for this user; not touching it",
                }
            )
        )
        return 1

    r["install_old"] = install(old, app, tmp / "install-old.log")
    r["old_registered"] = registered()
    r["old_selftest"] = selftest(app, local, tmp)
    marker = local / "JARVIS" / "data" / "kept.txt"
    marker.write_text("data from the old version", encoding="utf-8")
    db = local / "JARVIS" / "data" / "jarvis.db"
    db_size_before = db.stat().st_size if db.exists() else None

    r["install_new"] = install(new, app, tmp / "install-new.log")
    r["new_registered"] = registered()
    r["new_selftest"] = selftest(app, local, tmp)
    r["data_kept_after_upgrade"] = marker.exists() and db.exists() and db_size_before is not None
    smoke = subprocess.run([sys.executable, str(Path(__file__).with_name("smoke_test_build.py")), str(app)],
                           capture_output=True, text=True, timeout=900, check=False)  # fmt: skip
    try:
        r["smoke_installed"] = json.loads(smoke.stdout)["checks"]
    except (ValueError, KeyError):
        r["smoke_installed"] = {"error": smoke.stdout[-500:] + smoke.stderr[-500:]}
    r["program_files_read_only"] = not os.access(app / "jarvis.exe", os.W_OK)

    uninstaller = app / "unins000.exe"
    r["uninstall"] = subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                                    check=False, timeout=300).returncode  # fmt: skip
    for _ in range(60):  # the uninstaller finishes in a copy of itself
        if not (app / "jarvis.exe").exists() and registered() is None:
            break
        time.sleep(1)
    r["after_uninstall"] = {
        "program_removed": not (app / "jarvis.exe").exists(),
        "unregistered": registered() is None,
        "data_kept": marker.exists() and db.exists(),
    }
    checks = {
        "old installs": r["install_old"] == 0
        and (r["old_registered"] or {}).get("DisplayVersion") == "0.17.0",
        "old runs": r["old_selftest"].get("ok") is True
        and r["old_selftest"].get("mode") == "installed",
        "upgrade installs": r["install_new"] == 0
        and (r["new_registered"] or {}).get("DisplayVersion") == new.stem.split("-")[1],
        "upgraded runs": r["new_selftest"].get("ok") is True,
        "data kept on upgrade": r["data_kept_after_upgrade"],
        "smoke test installed": isinstance(r["smoke_installed"], dict)
        and all(v is True for v in r["smoke_installed"].values()),
        "program read-only": r["program_files_read_only"],
        "uninstall clean": r["uninstall"] == 0 and all(r["after_uninstall"].values()),
    }
    r["checks"], r["ok"] = checks, all(checks.values())
    print(json.dumps(r, indent=2, default=str))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
