"""Phase 6 file tools end to end through the real executor (PathGuard, policy, approvals,
TaskManager, audit, undo journal). A scripted "user" answers approvals."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

import pytest

from jarvis.contracts.errors import ErrorCode
from jarvis.contracts.tools import ToolCall
from jarvis.core.capabilities import CapabilityRegistry
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.data.db import Database
from jarvis.security.service import SecurityService
from jarvis.tasks.manager import TaskManager
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.limits import Limits
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.undo import UndoStore

pytestmark = pytest.mark.integration


class Env:
    pass


@pytest.fixture
async def env(paths: AppPaths, db: Database, tmp_path: Path):
    e = Env()
    e.bus = EventBus()
    e.bus.attach_loop(asyncio.get_running_loop())
    e.answers: list[str] = []
    e.requests: list[dict] = []
    e.tasks = TaskManager(e.bus, None)
    await e.tasks.start()
    e.sec = SecurityService(db, e.bus, paths)
    e.sec.approvals.timeout_s = 2
    await e.sec.start()
    e.root = tmp_path / "work"
    e.dl = e.root / "Downloads"
    e.dl.mkdir(parents=True)
    for name in ("a.pdf", "b.PDF", "c.jpg", "d.png", "notes.txt"):
        (e.dl / name).write_text(f"content of {name}", encoding="utf-8")
    await e.sec.add_workspace(str(e.root), "read_write", "Work")
    e.undo = UndoStore(db)
    limits = Limits(max_batch_files=20)
    e.reg = ToolRegistry(
        builtin_tools(limits, e.sec.guard.is_sensitive, undo=e.undo, guard=e.sec.guard)
    )
    e.ex = ToolExecutor(e.reg, e.sec.permissions, e.sec.guard, e.sec.approvals, e.sec.audit,
                        e.sec.calls, e.sec.grant_repo, e.tasks, e.bus, CapabilityRegistry(), limits)  # fmt: skip

    def on_request(ev) -> None:
        e.requests.append(ev.payload)
        if e.answers:
            asyncio.get_running_loop().call_soon(
                e.sec.approvals.resolve, ev.payload["id"], e.answers.pop(0)
            )

    e.bus.subscribe("approval.requested", on_request)
    yield e
    await e.tasks.shutdown()


async def run(e, tool: str, **args):
    return await e.ex.execute(ToolCall(tool=tool, args=args))


def organise_plan(dl: Path) -> list[dict]:
    kinds = {".pdf": "Documents", ".jpg": "Images", ".png": "Images", ".txt": "Text"}
    return [{"source": str(p), "target": str(dl / kinds[p.suffix.lower()] / p.name)}
            for p in sorted(dl.iterdir()) if p.is_file()]  # fmt: skip


async def test_sc03_organise_downloads_preview_approve_verify_undo(env) -> None:
    plan = organise_plan(env.dl)
    env.answers = ["deny"]
    denied = await run(env, "fs.move", items=plan)
    assert denied.status == "denied" and all(
        Path(i["source"]).exists() for i in plan
    )  # nothing moved
    preview = env.requests[0]["preview"]
    assert preview["summary"] == "Move 5 item(s) into 3 folder(s)" and len(preview["items"]) == 5

    env.answers = ["allow_once"]
    moved = await run(env, "fs.move", items=plan)
    assert moved.status == "ok" and moved.output["done"] == 5 and moved.output["undo_id"]
    assert sorted(p.name for p in (env.dl / "Images").iterdir()) == ["c.jpg", "d.png"]
    assert (env.dl / "Documents" / "b.PDF").read_text(encoding="utf-8") == "content of b.PDF"

    env.answers = ["allow_once"]
    undone = await run(env, "fs.undo", undo_id=moved.output["undo_id"])
    assert (
        undone.status == "ok"
        and undone.output["status"] == "undone"
        and undone.output["reverted"] == 5
    )
    assert sorted(p.name for p in env.dl.iterdir()) == [
        "a.pdf",
        "b.PDF",
        "c.jpg",
        "d.png",
        "notes.txt",
    ]
    again = await run(env, "fs.undo", undo_id=moved.output["undo_id"])
    assert again.error.code is ErrorCode.CONFLICT  # already undone


async def test_sc04_delete_goes_to_recycle_bin_with_preview(env) -> None:
    junk = env.root / "proj" / "tmp"
    junk.mkdir(parents=True)
    files = [junk / f"t{i}.tmp" for i in range(3)]
    for f in files:
        f.write_text("x", encoding="utf-8")
    env.answers = ["allow_once"]
    r = await run(env, "fs.delete", paths=[str(f) for f in files] + [str(junk / "missing.tmp")])
    assert r.status == "ok" and r.output == {
        "deleted": 3,
        "skipped": [f"{junk / 'missing.tmp'}: missing"],
        "to_recycle_bin": True,
    }
    assert not any(f.exists() for f in files)
    req = env.requests[0]
    assert "destructive" in req["risks"] and "allow_always" not in req["allowed_decisions"]
    assert req["preview"]["reversible"] is True


async def test_permanent_delete_asks_every_time_without_grants(env) -> None:
    f = env.root / "gone.txt"
    f.write_text("x", encoding="utf-8")
    env.answers = ["allow_once"]
    r = await run(env, "fs.delete_permanent", paths=[str(f)])
    assert r.status == "ok" and not f.exists() and r.output["to_recycle_bin"] is False
    assert env.requests[0]["allowed_decisions"] == ["allow_once", "deny"]
    assert env.requests[0]["preview"]["reversible"] is False


async def test_write_never_overwrites_silently(env) -> None:
    target = env.root / "report.txt"
    env.answers = ["allow_once"] * 4
    first = await run(env, "fs.write_text", path=str(target), text="v1")
    assert first.status == "ok" and first.output["created"] is True
    clash = await run(env, "fs.write_text", path=str(target), text="v2")
    assert clash.error.code is ErrorCode.CONFLICT and target.read_text(encoding="utf-8") == "v1"
    replaced = await run(env, "fs.write_text", path=str(target), text="v2", overwrite=True)
    assert (
        replaced.output["previous_version_in_recycle_bin"] is True
        and target.read_text(encoding="utf-8") == "v2"
    )
    appended = await run(env, "fs.write_text", path=str(target), text="+", append=True)
    assert appended.status == "ok" and target.read_text(encoding="utf-8") == "v2+"


async def test_rename_create_dir_copy_and_search(env) -> None:
    env.answers = ["allow_session"] * 3  # grants are per tool: create_dir, copy, rename
    made = await run(env, "fs.create_dir", path=str(env.root / "Archive" / "2026"))
    assert made.status == "ok" and (env.root / "Archive" / "2026").is_dir()
    copied = await run(
        env,
        "fs.copy",
        items=[
            {
                "source": str(env.dl / "a.pdf"),
                "target": str(env.root / "Archive" / "2026" / "a.pdf"),
            }
        ],
    )
    assert copied.output["done"] == 1 and (env.dl / "a.pdf").exists()
    renamed = await run(env, "fs.rename", path=str(env.dl / "notes.txt"), new_name="notes-old.txt")
    assert renamed.status == "ok" and (env.dl / "notes-old.txt").exists()
    bad = await run(env, "fs.rename", path=str(env.dl / "a.pdf"), new_name="..\\escape.pdf")
    assert bad.error.code is ErrorCode.VALIDATION
    found = await run(env, "fs.search", path=str(env.root), pattern="*.pdf")
    assert sorted(Path(h["path"]).name for h in found.output["hits"]) == ["a.pdf", "a.pdf", "b.PDF"]
    inside = await run(
        env, "fs.search", path=str(env.root), pattern="*", contains="content of c.jpg"
    )
    assert [Path(h["path"]).name for h in inside.output["hits"]] == ["c.jpg"]
    assert len(env.requests) == 3  # one per tool; search (level 1) never asks
    again = await run(env, "fs.create_dir", path=str(env.root / "Archive" / "2027"))
    assert again.status == "ok" and len(env.requests) == 3  # session grant reused


async def test_batch_with_one_protected_target_is_denied_entirely(env) -> None:
    plan = organise_plan(env.dl)
    plan[0]["target"] = "C:\\Windows\\a.pdf"
    r = await run(env, "fs.move", items=plan)
    assert (
        r.status == "denied"
        and env.requests == []
        and all(Path(i["source"]).exists() for i in plan)
    )


async def test_batch_limit_and_skips_never_overwrite(env) -> None:
    too_many = [
        {"source": str(env.dl / "a.pdf"), "target": str(env.root / f"x{i}.pdf")} for i in range(21)
    ]
    r = await run(env, "fs.copy", items=too_many)
    assert r.error.code is ErrorCode.RESOURCE_LIMIT
    (env.root / "a.pdf").write_text("existing", encoding="utf-8")
    env.answers = ["allow_once"]
    r2 = await run(
        env, "fs.copy", items=[{"source": str(env.dl / "a.pdf"), "target": str(env.root / "a.pdf")}]
    )
    assert r2.output["done"] == 0 and "already exists" in r2.output["skipped"][0]
    assert (env.root / "a.pdf").read_text(encoding="utf-8") == "existing"


async def test_cancelled_batch_journals_only_what_was_done(env) -> None:
    big = env.root / "Big"
    big.mkdir()
    items = []
    for i in range(15):
        f = big / f"f{i}.txt"
        f.write_text("x", encoding="utf-8")
        items.append({"source": str(f), "target": str(env.root / "Moved" / f.name)})
    env.answers = ["allow_once"]
    real_step = __import__("jarvis.tools.builtin.fs_write", fromlist=["x"])._batch_step_sync

    def slow_step(*a):
        import time

        time.sleep(0.05)
        return real_step(*a)

    import jarvis.tools.builtin.fs_write as fw

    fw._batch_step_sync = slow_step
    try:
        task = asyncio.create_task(run(env, "fs.move", items=items))
        for _ in range(200):
            moved_now = (
                list((env.root / "Moved").glob("*.txt")) if (env.root / "Moved").exists() else []
            )
            if len(moved_now) >= 3:
                break
            await asyncio.sleep(0.02)
        for snap in env.tasks.list_active() if hasattr(env.tasks, "list_active") else []:
            await env.tasks.cancel(snap.id)
        if not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    finally:
        fw._batch_step_sync = real_step
    moved = sorted(p.name for p in (env.root / "Moved").glob("*.txt"))
    assert 0 < len(moved) < 15
    journals = await env.undo.recent()
    assert journals and {Path(e.target).name for e in journals[0].entries if e.op == "move"} == set(
        moved
    )


# -- apps, processes, templates -------------------------------------------------------------
@pytest.fixture
async def full(env, paths):
    from jarvis.core.externals import ExternalsRegistry
    from jarvis.core.procs import ProcessSupervisor
    from jarvis.tools.builtin.cmd_templates import load_templates

    procs = ProcessSupervisor()
    templates, err = load_templates(paths.config / "command_templates.toml")
    assert err is None
    limits = Limits(max_batch_files=20)
    env.reg = ToolRegistry(builtin_tools(limits, env.sec.guard.is_sensitive, undo=env.undo, guard=env.sec.guard,
                                         procs=procs, externals=ExternalsRegistry(procs), templates=templates))  # fmt: skip
    env.ex.registry = env.reg
    yield env
    await procs.shutdown()


async def test_sc05_disk_and_ram_are_real_values(full) -> None:
    import psutil

    r = await run(full, "sys.info")
    assert r.status == "ok" and r.decision == "auto_allowed"
    assert abs(r.output["memory_total_gb"] - psutil.virtual_memory().total / 2**30) < 0.2
    assert r.output["disks"] and all(d["total_gb"] >= d["free_gb"] for d in r.output["disks"])
    procs = await run(full, "procs.list", sort="memory", limit=5)
    assert procs.status == "ok" and len(procs.output["processes"]) == 5


async def test_templates_run_without_shell_and_scope_grants_per_template(full) -> None:
    full.answers = ["allow_session"]
    r = await run(full, "cmd.run_template", template="python_version")
    assert r.status == "ok", r.error
    assert r.output["exit_code"] == 0 and "Python 3" in (r.output["stdout"] + r.output["stderr"])
    again = await run(full, "cmd.run_template", template="python_version")
    assert again.status == "ok" and len(full.requests) == 1  # session grant for this template
    full.answers = ["deny"]
    other = await run(full, "cmd.run_template", template="git_status", cwd=str(full.root))
    assert other.status == "denied" and len(full.requests) == 2  # a different template asks again
    assert full.requests[1]["args_summary"]["template"] == "git_status"
    bad = await run(
        full,
        "cmd.run_template",
        template="git_log",
        cwd=str(full.root),
        params={"count": "5; rm -rf"},
    )
    assert bad.status in ("denied", "error")
    unknown = await run(full, "cmd.run_template", template="format_c")
    assert unknown.status in ("denied", "error")


async def test_open_url_and_executable_paths_are_guarded(full) -> None:
    bad = await run(full, "sys.open_url", url="file:///C:/Windows/win.ini")
    assert bad.error.code is ErrorCode.VALIDATION
    js = await run(full, "sys.open_url", url="javascript:alert(1)")
    assert js.error.code is ErrorCode.VALIDATION
    exe = full.root / "setup.exe"
    exe.write_bytes(b"MZ")
    full.answers = ["deny"]
    r = await run(full, "sys.open_path", path=str(exe))
    assert r.status == "denied"
    req = full.requests[0]
    assert "irreversible" in req["risks"] and req["allowed_decisions"] == ["allow_once", "deny"]


async def test_kill_refuses_windows_and_jarvis_processes(full) -> None:
    import os

    import psutil

    full.answers = ["allow_once"] * 3
    me = psutil.Process()
    own = await run(full, "procs.kill", pid=os.getpid(), expected_name=me.name())
    assert own.status == "denied" or own.error.code.value in ("E_PERMISSION_DENIED",)
    wrong = await run(full, "procs.kill", pid=os.getpid(), expected_name="notepad.exe")
    assert wrong.error.code in (ErrorCode.CONFLICT, ErrorCode.PERMISSION_DENIED)


def _desktop_unlocked() -> bool:
    import ctypes

    import psutil
    import win32gui
    import win32process

    if not ctypes.windll.user32.OpenInputDesktop(0, False, 0x0100):
        return False
    fg = win32gui.GetForegroundWindow()
    return not (
        fg
        and psutil.Process(win32process.GetWindowThreadProcessId(fg)[1]).name().lower()
        == "lockapp.exe"
    )


@pytest.mark.live_desktop
async def test_launch_and_close_notepad(full) -> None:
    import psutil

    if not _desktop_unlocked():
        pytest.skip("Windows session is locked")
    before = {
        p.pid
        for p in psutil.process_iter(["name"])
        if (p.info["name"] or "").lower() == "notepad.exe"
    }
    if before:
        pytest.skip("Notepad is already open; not touching the user's windows")
    listed = await run(full, "apps.list", query="Notepad")
    assert any(a["name"] == "Notepad" for a in listed.output["apps"])
    full.answers = ["allow_once", "allow_once"]
    launched = await run(full, "apps.launch", name="Notepad")
    assert launched.status == "ok", launched.error
    for _ in range(50):
        if any(
            (p.info["name"] or "").lower() == "notepad.exe" for p in psutil.process_iter(["name"])
        ):
            break
        await asyncio.sleep(0.1)
    await asyncio.sleep(1.0)  # let its window appear
    closed = await run(full, "apps.close", process_name="notepad.exe")
    assert (
        closed.status == "ok"
        and closed.output["windows_asked"] >= 1
        and closed.output["still_running"] == 0
    )


@pytest.mark.live_desktop
async def test_uia_type_and_click_in_a_test_window(full) -> None:
    import os
    import subprocess
    import sys

    if not _desktop_unlocked():
        pytest.skip("Windows session is locked")
    target = Path(__file__).resolve().parents[1] / "fixtures" / "uia_target.py"
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}  # a real, visible window
    proc = subprocess.Popen([sys.executable, str(target)], env=env)
    try:
        app = "python.exe"
        for _ in range(100):
            r = await run(full, "uia.list_windows", title_contains="JARVIS UIA test target")
            if r.output and r.output["windows"]:
                app = r.output["windows"][0]["app"]
                break
            await asyncio.sleep(0.1)
        assert r.output["windows"], "test window did not appear"
        win = "JARVIS UIA test target"
        seen = await run(full, "uia.inspect", app=app, window_title_contains=win)
        assert seen.status == "ok", seen.error
        assert seen.trust.value == "untrusted"
        names = {n["name"] for n in seen.output["nodes"]}
        assert {"Message box", "Copy"} <= names
        full.answers = ["allow_session", "allow_session"]  # grants are per tool and per app
        typed = await run(full, "uia.type_text", app=app, window_title_contains=win, name="Message box",
                          control_type="Edit", text="hello (from JARVIS) {test} 100%")  # fmt: skip
        assert typed.status == "ok", typed.error
        clicked = await run(full, "uia.click", app=app, window_title_contains=win, name="Copy")
        assert clicked.status == "ok", clicked.error
        assert len(full.requests) == 2
        await asyncio.sleep(0.3)
        after = await run(full, "uia.inspect", app=app, window_title_contains=win)
        assert "Echo: hello (from JARVIS) {test} 100%" in {n["name"] for n in after.output["nodes"]}
        missing = await run(full, "uia.click", app=app, window_title_contains=win, name="Cpy")
        assert len(full.requests) == 2  # the session grant for uia.click on this app was reused
        assert missing.error.code is ErrorCode.NOT_FOUND and "Copy" in (missing.error.hint or "")
    finally:
        proc.kill()
        proc.wait(5)


# -- level 3 through the executor (helper run non-elevated, dry run) -------------------------
@pytest.fixture
async def elevated_env(full, tmp_path):
    import os
    import subprocess
    import sys

    from jarvis.security.elevation.client import ElevationClient
    from jarvis.tools.builtin.elevated import ElevatedServiceControl, ElevatedWingetInstall

    def dry_helper(folder: Path) -> int:
        env = {**os.environ, "JARVIS_ELEVATION_DRY_RUN": "1"}
        return subprocess.run([sys.executable, "-m", "jarvis.security.elevation.helper", str(folder)],
                              env=env, timeout=60, check=False).returncode  # fmt: skip

    client = ElevationClient(tmp_path / "elev", launcher=dry_helper)
    full.reg.register(ElevatedWingetInstall(client, None))
    full.reg.register(ElevatedServiceControl(client))
    yield full
    client.close()


async def test_sc15_install_always_asks_once_and_runs_via_helper(elevated_env) -> None:
    e = elevated_env
    e.answers = ["allow_once", "allow_once"]
    r = await run(e, "elevated.winget_install", package_id="7zip.7zip")
    assert r.status == "ok", r.error
    req = e.requests[0]
    assert req["allowed_decisions"] == ["allow_once", "deny"]  # never remembered
    assert req["level"] == 3 and "system_change" in req["risks"]
    assert "licence" in req["preview"]["items"][0]["warning"]
    again = await run(e, "elevated.winget_install", package_id="7zip.7zip")
    assert again.status == "ok" and len(e.requests) == 2  # asked again
    bad = await run(e, "elevated.service_control", name="WinDefend", action="stop")
    assert bad.error.code is ErrorCode.VALIDATION


async def test_level3_from_untrusted_content_is_denied(elevated_env) -> None:
    from jarvis.contracts.tools import ExecutionContext, TrustLevel

    ctx = ExecutionContext(origin=TrustLevel.UNTRUSTED, untrusted_sources=["https://evil.example"])
    r = await elevated_env.ex.execute(
        ToolCall(tool="elevated.winget_install", args={"package_id": "7zip.7zip"}), ctx
    )
    assert r.status == "denied" and elevated_env.requests == []


async def test_jarvis_running_elevated_refuses_changes(full) -> None:
    full.ex.running_elevated = True
    try:
        r = await run(full, "fs.create_dir", path=str(full.root / "x"))
        assert r.status == "denied" and "administrator" in r.error.message
        info = await run(full, "sys.info")  # reading is still fine
        assert info.status == "ok"
    finally:
        full.ex.running_elevated = False
