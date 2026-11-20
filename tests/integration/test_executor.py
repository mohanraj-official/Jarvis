"""ToolExecutor end to end: real DB, TaskManager, audit log, PathGuard and built-in tools, plus a
scripted destructive tool. A fake "user" answers approval requests from the event bus."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from pydantic import BaseModel

from jarvis.contracts.errors import ErrorCode
from jarvis.contracts.tools import (
    ActionPreview,
    ExecutionContext,
    PermissionLevel,
    PreviewItem,
    RiskFlag,
    StrictModel,
    ToolCall,
    ToolSpec,
    TrustLevel,
)
from jarvis.core.capabilities import CapabilityRegistry
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.data.db import Database
from jarvis.security.service import SecurityService
from jarvis.tasks.manager import TaskManager
from jarvis.tools.base import Tool
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.limits import Limits
from jarvis.tools.registry import ToolRegistry

pytestmark = pytest.mark.integration


class DelArgs(StrictModel):
    path: str


class DelOut(BaseModel):
    deleted: str


class FakeDelete(Tool):
    """Stands in for a Phase 6 destructive tool; records instead of deleting."""

    spec = ToolSpec(
        name="fs.delete", title="Move a file to the Recycle Bin", description="test double",
        input_model=DelArgs, output_model=DelOut, level=PermissionLevel.NORMAL,
        risks=frozenset({RiskFlag.DESTRUCTIVE}), supports_preview=True, timeout_s=5,
        path_args=(("path", "delete"),),
    )  # fmt: skip

    def __init__(self) -> None:
        self.ran: list[str] = []

    async def preview(self, args: DelArgs, ctx: ExecutionContext) -> ActionPreview:
        return ActionPreview(
            summary="Delete 1 file", items=[PreviewItem(action="delete", source=args.path)]
        )

    async def run(self, args: DelArgs, ctx: ExecutionContext) -> DelOut:
        self.ran.append(args.path)
        return DelOut(deleted=args.path)


class SlowArgs(StrictModel):
    seconds: float


class Slow(Tool):
    spec = ToolSpec(name="web.search", title="Wait", description="test double", input_model=SlowArgs,
                    output_model=DelOut, level=PermissionLevel.READ, timeout_s=0.3)  # fmt: skip

    async def run(self, args: SlowArgs, ctx: ExecutionContext) -> DelOut:
        await asyncio.sleep(args.seconds)
        return DelOut(deleted="")


class Env:
    pass


@pytest.fixture
async def env(paths: AppPaths, db: Database, tmp_path: Path):
    e = Env()
    e.bus = EventBus()
    e.bus.attach_loop(asyncio.get_running_loop())
    e.answers: list[str] = []  # decisions the scripted user gives, in order
    e.requests = []
    e.tasks = TaskManager(e.bus, None)
    await e.tasks.start()
    e.sec = SecurityService(db, e.bus, paths)
    e.sec.approvals.timeout_s = 2
    await e.sec.start()
    e.home = tmp_path / "home-area"
    (e.home / "Docs").mkdir(parents=True)
    (e.home / "Docs" / "notes.txt").write_text("hello from notes", encoding="utf-8")
    (e.home / "Docs" / "secret.kdbx").write_bytes(b"vault")
    (e.home / "Elsewhere").mkdir()
    (e.home / "Elsewhere" / "x.txt").write_text("outside", encoding="utf-8")
    e.docs = await e.sec.add_workspace(str(e.home / "Docs"), "read_write", "Docs")
    e.fake = FakeDelete()
    limits = Limits(max_read_bytes=10_000, max_output_bytes=2_000)
    e.registry = ToolRegistry([*builtin_tools(limits, e.sec.guard.is_sensitive), e.fake, Slow()])
    e.ex = ToolExecutor(e.registry, e.sec.permissions, e.sec.guard, e.sec.approvals, e.sec.audit,
                        e.sec.calls, e.sec.grant_repo, e.tasks, e.bus, CapabilityRegistry(), limits)  # fmt: skip

    def on_request(ev) -> None:
        e.requests.append(ev.payload)
        if e.answers:
            answer = e.answers.pop(0)
            asyncio.get_running_loop().call_soon(e.sec.approvals.resolve, ev.payload["id"], answer)

    e.bus.subscribe("approval.requested", on_request)
    yield e
    await e.tasks.shutdown()


async def run(e, tool: str, ctx: ExecutionContext | None = None, **args):
    return await e.ex.execute(ToolCall(tool=tool, args=args), ctx)


async def test_read_tools_inside_scope_are_allowed_and_recorded(env) -> None:
    r = await run(env, "fs.read_text", path=str(env.home / "Docs" / "notes.txt"))
    assert (
        r.status == "ok" and r.output["text"] == "hello from notes" and r.decision == "auto_allowed"
    )
    assert r.trust is TrustLevel.UNTRUSTED  # file contents are data, never instructions
    listing = await run(env, "fs.list", path=str(env.home / "Docs"))
    names = [x["name"] for x in listing.output["entries"]]
    assert names == ["notes.txt"] and listing.output["hidden_sensitive"] == 1
    info = await run(env, "sys.info")
    assert info.status == "ok" and info.output["memory_total_gb"] > 0
    rows = await env.sec.recent_calls()
    assert {row["tool"] for row in rows} == {"fs.read_text", "fs.list", "sys.info"}
    assert all(row["status"] == "ok" for row in rows)
    assert (await env.sec.audit.verify()).ok


async def test_sensitive_and_rejected_paths_are_denied_without_asking(env) -> None:
    r = await run(env, "fs.read_text", path=str(env.home / "Docs" / "secret.kdbx"))
    assert r.status == "denied" and r.error.code is ErrorCode.PERMISSION_DENIED
    r2 = await run(env, "fs.read_text", path=str(env.home / "Docs" / ".." / "Elsewhere" / "x.txt"))
    assert r2.status == "denied" and "'..'" in r2.error.message
    r3 = await run(env, "fs.read_text", path="C:\\Windows\\win.ini")
    assert r3.status == "denied"
    assert env.requests == []


async def test_reading_outside_scope_asks_and_respects_the_answer(env) -> None:
    env.answers = ["deny", "allow_once"]
    target = str(env.home / "Elsewhere" / "x.txt")
    r = await run(env, "fs.read_text", path=target)
    assert (
        r.status == "denied"
        and r.error.code is ErrorCode.USER_REJECTED
        and r.decision == "rejected_user"
    )
    r2 = await run(env, "fs.read_text", path=target)
    assert r2.status == "ok" and r2.output["text"] == "outside" and r2.decision == "approved"
    assert env.requests[0]["allowed_decisions"] == ["allow_once", "deny"]


async def test_destructive_tool_preview_session_grant_and_revoke(env) -> None:
    target = str(env.home / "Docs" / "notes.txt")
    env.answers = ["allow_session"]
    r = await run(env, "fs.delete", path=target)
    assert r.status == "ok" and env.fake.ran == [target]
    req = env.requests[0]
    assert (
        req["preview"]["summary"] == "Delete 1 file"
        and "allow_always" not in req["allowed_decisions"]
    )
    assert req["default_decision"] == "deny"
    # session grant: second call runs without asking
    r2 = await run(env, "fs.delete", path=target)
    assert r2.status == "ok" and r2.decision == "auto_allowed" and len(env.requests) == 1
    grant = env.sec.grants()[0]
    assert not grant.persistent and grant.scope["path_prefix"].lower().endswith("docs")
    await env.sec.revoke_grant(grant.id)
    env.answers = ["deny"]
    r3 = await run(env, "fs.delete", path=target)
    assert r3.status == "denied" and len(env.requests) == 2


async def test_untrusted_origin_forces_ask_and_shows_source(env) -> None:
    ctx = ExecutionContext(
        origin=TrustLevel.UNTRUSTED, untrusted_sources=["https://evil.example/page"]
    )
    env.answers = ["deny"]
    r = await run(env, "fs.delete", ctx, path=str(env.home / "Docs" / "notes.txt"))
    assert r.status == "denied" and env.fake.ran == []
    req = env.requests[0]
    assert req["untrusted_sources"] == ["https://evil.example/page"]
    assert req["allowed_decisions"] == ["allow_once", "deny"]


async def test_approval_timeout_denies(env) -> None:
    env.sec.approvals.timeout_s = 0.3
    r = await run(env, "fs.delete", path=str(env.home / "Docs" / "notes.txt"))  # nobody answers
    assert r.status == "denied" and r.decision == "timed_out_approval" and env.fake.ran == []
    row = (await env.sec.recent_calls())[0]
    assert row["decision"] == "timed_out_approval"


async def test_cancelling_a_waiting_call_withdraws_the_approval(env) -> None:
    resolved = []
    env.bus.subscribe("approval.resolved", lambda ev: resolved.append(ev.payload))
    task = asyncio.create_task(run(env, "fs.delete", path=str(env.home / "Docs" / "notes.txt")))
    for _ in range(100):
        if env.sec.approvals.pending():
            break
        await asyncio.sleep(0.01)
    assert env.sec.approvals.pending()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(50):
        if resolved:
            break
        await asyncio.sleep(0.01)
    assert resolved and resolved[0]["withdrawn"] and not env.sec.approvals.pending()
    assert (await env.sec.recent_calls())[0]["status"] == "cancelled"


async def test_other_tasks_keep_running_while_an_approval_waits(env) -> None:
    waiting = asyncio.create_task(run(env, "fs.delete", path=str(env.home / "Docs" / "notes.txt")))
    for _ in range(100):
        if env.sec.approvals.pending():
            break
        await asyncio.sleep(0.01)
    r = await run(env, "sys.info")  # not blocked by the pending approval
    assert r.status == "ok"
    env.sec.approvals.deny_all()
    assert (await waiting).status == "denied"


async def test_validation_timeout_unknown_and_output_truncation(env) -> None:
    bad = await run(env, "fs.read_text", path=str(env.home / "Docs" / "notes.txt"), extra=1)
    assert bad.status == "error" and bad.error.code is ErrorCode.VALIDATION
    wrong_type = await run(env, "fs.read_text", path=123)
    assert wrong_type.error.code is ErrorCode.VALIDATION  # strict: no coercion
    unknown = await run(env, "nope.tool")
    assert unknown.error.code is ErrorCode.VALIDATION
    slow = await run(env, "web.search", seconds=2.0)
    assert slow.status == "timeout" and slow.error.code is ErrorCode.TIMEOUT
    big = env.home / "Docs" / "big.txt"
    big.write_text("x" * 9000, encoding="utf-8")
    r = await run(env, "fs.read_text", path=str(big))
    assert r.status == "ok" and r.truncated and r.output["text"].endswith("[… truncated]")
    too_big = env.home / "Docs" / "huge.txt"
    too_big.write_text("y" * 20_000, encoding="utf-8")
    r2 = await run(env, "fs.read_text", path=str(too_big))
    assert r2.error.code is ErrorCode.RESOURCE_LIMIT


async def test_always_grant_persists_across_restart(env, paths, db) -> None:
    class WArgs(StrictModel):
        path: str

    class Write(Tool):
        spec = ToolSpec(name="fs.write_text", title="Write", description="t", input_model=WArgs,
                        output_model=DelOut, level=PermissionLevel.NORMAL, path_args=(("path", "write"),))  # fmt: skip

        async def run(self, args, ctx):
            return DelOut(deleted="")

    env.registry.register(Write())
    env.answers = ["allow_always"]
    target = str(env.home / "Docs" / "new.txt")
    assert (await run(env, "fs.write_text", path=target)).status == "ok"
    assert [g.persistent for g in env.sec.grants()] == [True]
    restarted = SecurityService(db, env.bus, paths)
    await restarted.start()
    assert [g.tool_pattern for g in restarted.grants()] == ["fs.write_text"]
    assert len(await restarted.workspaces()) == 1


async def test_audit_chain_detects_tampering_after_1000_entries(env, db) -> None:
    for i in range(1000):
        await env.sec.audit.append(actor="test", action="bulk", outcome="ok", details={"i": i})
    v = await env.sec.audit.verify()
    assert v.ok and v.entries >= 1000
    with pytest.raises(Exception, match="append-only"):
        await db.execute("UPDATE audit_log SET outcome='x' WHERE seq=5")
    with pytest.raises(Exception, match="append-only"):
        await db.execute("DELETE FROM audit_log WHERE seq=5")
    # An attacker with raw file access drops the trigger and edits a row: verify() notices.
    await db.execute("DROP TRIGGER audit_log_no_update")
    await db.execute("UPDATE audit_log SET details_json='{\"i\":-1}' WHERE seq=500")
    bad = await env.sec.audit.verify()
    assert not bad.ok and bad.first_bad_seq == 500 and "changed" in bad.reason


async def test_secrets_are_redacted_from_records(env) -> None:
    r = await run(
        env, "fs.read_text", path=str(env.home / "Docs" / "notes.txt"), token="ghp_" + "a" * 36
    )
    assert r.status == "error"  # unknown field
    row = (await env.sec.recent_calls())[0]
    assert "ghp_" not in row["args_json"]
    audit = await env.sec.audit.recent(1)
    assert "ghp_" not in audit[0]["details_json"]


async def test_location_changes_are_audited_and_validated(env) -> None:
    from jarvis.contracts.errors import JarvisError

    with pytest.raises(JarvisError) as err:
        await env.sec.add_workspace("C:\\Windows", "read")
    assert err.value.code is ErrorCode.PERMISSION_DENIED
    with pytest.raises(JarvisError):
        await env.sec.add_workspace("C:\\", "read")
    with pytest.raises(JarvisError) as dup:
        await env.sec.add_workspace(str(env.home / "Docs").upper(), "read")
    assert dup.value.code is ErrorCode.CONFLICT
    await env.sec.set_workspace_access(env.docs.id, "read")
    r = await run(env, "fs.delete", path=str(env.home / "Docs" / "notes.txt"))
    assert r.status == "denied" and "reading only" in r.error.message
    actions = [a["action"] for a in await env.sec.audit.recent(20)]
    assert "location.added" in actions and "location.access_changed" in actions


class ProgArgs(StrictModel):
    path: str


class ProgOut(BaseModel):
    outputs: list[str]
    meta: list[str]


class Progressing(Tool):
    """A media-like tool: reports progress and returns files with details (Phase 13)."""

    # named after a tool the shipped policy allows, so no approval is needed in this test
    spec = ToolSpec(name="memory.search", title="Progress", description="test double",
                    input_model=ProgArgs, output_model=ProgOut, level=PermissionLevel.READ,
                    path_args=(("path", "read"),))  # fmt: skip

    async def run(self, args: ProgArgs, ctx: ExecutionContext) -> ProgOut:
        for i in range(5):
            ctx.progress(i / 4, f"step {i}")
            await asyncio.sleep(0.01)
        return ProgOut(outputs=[args.path], meta=["notes.txt: 16 bytes"])


async def test_progress_events_and_file_details_reach_the_chat(env) -> None:
    """``tool.progress`` lets the chat's action card show progress (throttled, first and last
    always sent); ``tool.completed`` carries the single ``path`` input and per-output details."""
    env.registry.register(Progressing())
    progress, done = [], []
    env.bus.subscribe("tool.progress", lambda ev: progress.append(ev.payload))
    env.bus.subscribe("tool.completed", lambda ev: done.append(ev.payload))
    note = str(env.home / "Docs" / "notes.txt")
    r = await run(env, "memory.search", ExecutionContext(), path=note)
    await asyncio.sleep(0.05)
    assert r.status == "ok", r.error
    assert progress[0]["fraction"] == 0.0 and progress[-1]["fraction"] == 1.0
    assert all(p["call_id"] == r.call_id and "conversation_id" in p for p in progress)
    assert len(progress) < 5  # throttled
    summary = done[-1]
    assert summary["inputs"] == [note] and summary["outputs"] == [note]
    assert summary["meta"] == ["notes.txt: 16 bytes"]
