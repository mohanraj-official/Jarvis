"""Smoke test for a built or installed JARVIS (prompt 18 §8.7, FR-PKG-005).

Checks, against the folder that holds jarvis.exe:
 1. layout: the four programs, the runtime folder, bundled config and licences;
 2. self-test with an explicit data folder (JARVIS_HOME): database created and migrated,
    services start, a child process is cancelled; version matches;
 3. installed mode: with no JARVIS_HOME, data goes to %LOCALAPPDATA%\\JARVIS (pointed at a
    temporary folder here, so your real data is never touched);
 4. helpers start: speech worker (as the self-test child), Piper, elevated helper (refuses to
    run without a signed request);
 5. the real window: launch → "UI ready" (cold start measured), then closed like Quit → exit 0,
    no process left (SC-18).

Usage:  uv run python scripts/smoke_test_build.py build\\dist\\JARVIS
        uv run python scripts/smoke_test_build.py "%LOCALAPPDATA%\\Programs\\JARVIS"
Exit code 0 when everything passes; a JSON report is printed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

PROGRAMS = ["jarvis.exe", "jarvis-stt.exe", "jarvis-piper.exe", "jarvis-elevated.exe"]
NO_WINDOW = 0x08000000


def run(argv: list[str], env: dict[str, str], timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout,
                          creationflags=NO_WINDOW, check=False)  # fmt: skip


def check_layout(app: Path) -> dict:
    missing = [p for p in PROGRAMS if not (app / p).is_file()]
    internal = app / "_internal"
    config = sorted(p.name for p in (internal / "config").glob("*.toml"))
    licences = sorted(p.name for p in (internal / "licenses").glob("*.txt"))
    return {
        "ok": not missing
        and (internal / "THIRD_PARTY_LICENSES.md").is_file()
        and len(config) >= 7
        and {"GPL-3.0.txt", "LGPL-3.0.txt", "SOURCE_OFFER.txt"} <= set(licences),
        "missing": missing,
        "config": config,
        "licences": licences,
        "size_mb": round(sum(f.stat().st_size for f in app.rglob("*") if f.is_file()) / 2**20),
    }


def selftest(app: Path, env: dict[str, str], tmp: Path) -> dict:
    report = tmp / f"selftest-{uuid.uuid4().hex[:6]}.json"
    t0 = time.perf_counter()
    proc = run([str(app / "jarvis.exe"), "--headless", "--selftest", "--report", str(report)], env)
    out = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
    return {"exit": proc.returncode, "seconds": round(time.perf_counter() - t0, 1), **out}


def main() -> int:
    app = Path(sys.argv[1] if len(sys.argv) > 1 else "build/dist/JARVIS").resolve()
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-smoke-"))
    base = {k: v for k, v in os.environ.items() if k not in ("JARVIS_HOME", "QT_QPA_PLATFORM")}
    results: dict = {"app": str(app), "layout": check_layout(app)}

    from jarvis import __version__ as source_version

    # 2. explicit data folder
    env = {**base, "JARVIS_HOME": str(tmp / "home")}
    st = selftest(app, env, tmp)
    results["selftest"] = st
    results["selftest"]["version_matches"] = st.get("version") == source_version
    results["selftest"]["db_created"] = (tmp / "home" / "data" / "jarvis.db").is_file()

    # 3. installed mode, LOCALAPPDATA redirected to a temporary folder
    local = tmp / "localappdata"
    local.mkdir()
    env_inst = {**base, "LOCALAPPDATA": str(local)}
    st2 = selftest(app, env_inst, tmp)
    results["installed_mode"] = {
        "exit": st2.get("exit"), "ok": st2.get("ok"),
        "mode": (st2.get("paths") or {}).get("mode"),
        "db_created": (local / "JARVIS" / "data" / "jarvis.db").is_file(),
        "resources_inside_app": str(app) in (st2.get("paths") or {}).get("resources", ""),
    }  # fmt: skip

    # 4. helpers
    sleeper = run([str(app / "jarvis-stt.exe"), "--sleep", "0"], env, timeout=60)
    piper = run([str(app / "jarvis-piper.exe"), "--help"], env, timeout=60)
    elevated = run([str(app / "jarvis-elevated.exe")], env, timeout=60)
    results["helpers"] = {
        "stt_starts": sleeper.returncode == 0 and sleeper.stdout.strip().isdigit(),
        "piper_starts": piper.returncode == 0 and "usage" in (piper.stdout + piper.stderr).lower(),
        "elevated_refuses_without_request": elevated.returncode == 2,
    }

    # 5. the window: cold start and a clean close
    results["window"] = window_check(app, base, tmp)

    checks = {
        "layout": results["layout"]["ok"],
        "selftest": st.get("exit") == 0 and st.get("ok") is True,
        "version": results["selftest"]["version_matches"],
        "database": results["selftest"]["db_created"],
        "installed_mode": results["installed_mode"]["ok"] is True
        and results["installed_mode"]["mode"] == "installed"
        and results["installed_mode"]["db_created"],
        "helpers": all(results["helpers"].values()),
        "window": results["window"].get("ok") is True,
    }
    results["checks"] = checks
    results["ok"] = all(checks.values())
    print(json.dumps(results, indent=2, default=str))
    return 0 if results["ok"] else 1


def window_check(app: Path, base: dict[str, str], tmp: Path) -> dict:
    import psutil
    import win32con
    import win32gui
    import win32process

    home = tmp / "window-home"
    (home / "data").mkdir(parents=True)
    (home / "data" / "settings.toml").write_text(
        "version = 1\n[general]\nclose_to_tray = false\n[security]\nlocations_onboarded = true\n",
        encoding="utf-8",
    )
    env = {**base, "JARVIS_HOME": str(home)}
    t0 = time.perf_counter()
    proc = subprocess.Popen([str(app / "jarvis.exe"), "--instance", uuid.uuid4().hex], env=env)
    log = home / "logs" / "jarvis.log"
    ready = None
    while time.perf_counter() - t0 < 60 and ready is None:
        if log.exists():
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                if '"UI ready"' in line:
                    ready = time.perf_counter() - t0
        time.sleep(0.05)
    out: dict = {"ready_s": round(ready, 2) if ready else None}
    time.sleep(3)
    try:
        p = psutil.Process(proc.pid)
        out["rss_mb"] = round(p.memory_info().rss / 2**20)
        kids = [c.pid for c in p.children(recursive=True)]
    except psutil.Error:
        kids = []
    found: list[int] = []

    def cb(hwnd: int, _arg: object) -> bool:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid == proc.pid and win32gui.GetWindowText(hwnd) == "JARVIS":
            found.append(hwnd)
        return True

    win32gui.EnumWindows(cb, None)
    if found:
        t1 = time.perf_counter()
        win32gui.PostMessage(found[0], win32con.WM_CLOSE, 0, 0)
        try:
            out["exit"] = proc.wait(20)
            out["shutdown_s"] = round(time.perf_counter() - t1, 2)
        except subprocess.TimeoutExpired:
            proc.kill()
            out["exit"] = "killed"
    else:
        proc.kill()
        out["exit"] = "no window"
    out["children_left"] = [k for k in kids if psutil.pid_exists(k)]
    out["ok"] = bool(ready) and out.get("exit") == 0 and not out["children_left"]
    return out


if __name__ == "__main__":
    sys.exit(main())
