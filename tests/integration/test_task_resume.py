"""Resume after a crash (prompt 15 §14, SC-17, NFR-REL-002): a real indexing process is killed
mid-run; at the next start its task is INTERRUPTED; Resume continues from the folder's checkpoint
and finishes with every file indexed once. Also: tasks that were still waiting are queued again,
retry of a temporary failure, damaged checkpoints, administrator tasks, tool resumes."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tasks import TaskSpec, TaskState
from jarvis.contracts.tools import ToolResult, TrustLevel
from jarvis.core.events import EventBus
from jarvis.data import migrate
from jarvis.data.db import Database
from jarvis.data.repos.documents import DocumentRepository
from jarvis.data.repos.tasks import TaskRepository
from jarvis.memory.indexer import DocumentIndexer
from jarvis.tasks.manager import TaskManager
from jarvis.tools.executor import ToolExecutor

pytestmark = pytest.mark.integration
S = TaskState
REPO = Path(__file__).resolve().parents[2]
FILES = 240

CHILD = r"""
import asyncio, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[3])
from jarvis.core.events import EventBus
from jarvis.data import migrate
from jarvis.data.db import Database
from jarvis.data.repos.documents import DocumentRepository
from jarvis.data.repos.tasks import TaskRepository
from jarvis.memory import indexer as ix
from jarvis.tasks.manager import TaskManager

ix.BATCH = 10
real = ix.DocumentIndexer._index_one
async def slow(self, path, folder):
    await asyncio.sleep(0.02)  # make the run long enough to be killed half way
    return await real(self, path, folder)
ix.DocumentIndexer._index_one = slow

async def main():
    await asyncio.to_thread(migrate.migrate, Path(sys.argv[1]), Path(sys.argv[1]).parent / "backups")
    db = Database(Path(sys.argv[1]))
    await db.open()
    bus = EventBus(); bus.attach_loop(asyncio.get_running_loop())
    tm = TaskManager(bus, TaskRepository(db)); await tm.start()
    indexer = ix.DocumentIndexer(DocumentRepository(db), tm, bus, None)
    folder = await indexer.add_folder(sys.argv[2])
    await indexer.index_folder(folder.id)
    print("started", flush=True)
    await asyncio.sleep(3600)

asyncio.run(main())
"""


def peek(path: Path):
    """Progress of the child's indexing, read-only (the child owns the database)."""
    import sqlite3

    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1)
        try:
            return con.execute("SELECT files_done, checkpoint FROM indexed_folders").fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None  # not created yet, or busy: look again


async def open_db(path: Path) -> Database:
    await asyncio.to_thread(migrate.migrate, path, path.parent / "backups")
    db = Database(path)
    await db.open()
    return db


async def test_sc17_crash_during_indexing_then_resume(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    for i in range(FILES):
        (docs / f"note{i:04d}.txt").write_text(
            f"note number {i} about resumable indexing", encoding="utf-8"
        )
    db_path = tmp_path / "jarvis.db"
    script = tmp_path / "child.py"
    script.write_text(CHILD, encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(script), str(db_path), str(docs), str(REPO / "src")],
                            stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
    try:
        deadline = time.monotonic() + 60
        done = 0
        while time.monotonic() < deadline:
            await asyncio.sleep(0.2)
            if db_path.exists():
                row = peek(db_path)  # read-only: never migrate a database another process writes
                if row and row[1] and row[0] >= 40:
                    done = row[0]
                    break
        assert done >= 40, "the child never wrote a checkpoint"
    finally:
        psutil.Process(proc.pid).kill()  # a crash: no clean shutdown
        proc.wait(10)
    assert done < FILES  # killed half way

    db = await open_db(db_path)
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    tm = TaskManager(bus, TaskRepository(db))
    try:
        interrupted = await tm.start()
        assert len(interrupted) == 1  # NFR-REL-002
        task_id = interrupted[0]
        snap = await tm.repo.get(task_id)
        assert snap.status is S.INTERRUPTED and snap.kind == "memory.index" and snap.resumable
        indexer = DocumentIndexer(DocumentRepository(db), tm, bus, None)
        await indexer.start()
        tm.register_resumer("memory.index", indexer.resumer)
        assert tm.can_resume(snap)
        before = (await db.fetchone("SELECT COUNT(*) FROM documents"))[0]
        assert 0 < before < FILES
        t0 = time.perf_counter()
        handle = await tm.resume_task(task_id)
        final = await asyncio.wait_for(handle.wait(), 60)
        assert final.status is S.SUCCEEDED and final.attempt == 2
        assert final.result["files"] == FILES
        assert final.result["indexed"] <= FILES - before + 10  # continued, did not start over
        assert (await db.fetchone("SELECT COUNT(*) FROM documents"))[0] == FILES  # each once
        events = [e["type"] for e in await tm.events(task_id)]
        assert "interrupted" in events and "resume" in events
        print(
            f"\nSC-17: killed at {done}/{FILES}, resumed and finished in {time.perf_counter() - t0:.1f} s"
        )
    finally:
        await tm.shutdown()
        await db.close()


async def test_waiting_tasks_are_queued_again_after_restart(tmp_path: Path) -> None:
    db = await open_db(tmp_path / "a.db")
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    first = TaskManager(bus, TaskRepository(db), slots={"io": 1})
    await first.start()
    gate = asyncio.Event()

    async def busy(ctx):
        await gate.wait()

    await first.submit(TaskSpec(kind="test.busy", title="Busy"), busy)
    waiting = await first.submit(
        TaskSpec(kind="test.redo", title="Waiting job", input={"n": 7}), busy
    )
    unknown = await first.submit(TaskSpec(kind="test.unknown", title="No resumer"), busy)
    await first.flush()
    # simulate a crash: the old manager stops writing anything, then just disappears
    first._writer.cancel()
    first._queue = None
    for e in list(first._entries.values()):
        if e.aio_task:
            e.aio_task.cancel()
    second = TaskManager(bus, TaskRepository(db))
    try:
        interrupted = await second.start()
        assert waiting.id in interrupted and unknown.id in interrupted
        seen = {}

        async def resumer(snap, cp):
            async def run(ctx):
                seen["n"] = snap.input["n"]
                return {"redone": True}

            return run

        second.register_resumer("test.redo", resumer)
        requeued = await second.recover()
        assert requeued == [waiting.id]
        snap = await second.wait(waiting.id)
        assert snap.status is S.SUCCEEDED and snap.attempt == 2 and seen == {"n": 7}
        types = [e["type"] for e in await second.events(unknown.id)]
        assert (
            "not_requeued" in types and (await second.repo.get(unknown.id)).status is S.INTERRUPTED
        )
    finally:
        await second.shutdown()
        await db.close()


async def test_retry_damaged_checkpoint_and_elevated(tmp_path: Path) -> None:
    db = await open_db(tmp_path / "b.db")
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    tm = TaskManager(bus, TaskRepository(db))
    await tm.start()
    try:
        tries = {"n": 0}

        async def flaky(ctx):
            tries["n"] += 1
            if tries["n"] == 1:
                raise JarvisError.of(ErrorCode.TIMEOUT, "The server was busy.", retryable=True)
            return {"ok": True}

        async def resumer(snap, cp):
            return flaky

        tm.register_resumer("test.flaky", resumer)
        h = await tm.submit(TaskSpec(kind="test.flaky", title="Flaky"), flaky)
        assert (await h.wait()).status is S.TIMED_OUT
        r = await tm.retry(h.id)
        snap = await r.wait()
        assert snap.status is S.SUCCEEDED and snap.attempt == 2 and tries["n"] == 2

        async def hard(ctx):
            raise JarvisError.of(ErrorCode.VALIDATION, "Bad input.")

        tm.register_resumer("test.hard", lambda s, c: asyncio.sleep(0, hard))
        h2 = await tm.submit(TaskSpec(kind="test.hard", title="Hard"), hard)
        await h2.wait()
        with pytest.raises(JarvisError, match="not temporary"):
            await tm.retry(h2.id)

        # a damaged checkpoint: the record becomes FAILED with a hint
        tm.register_resumer("test.cp", lambda s, c: asyncio.sleep(0, flaky))
        h3 = await tm.submit(
            TaskSpec(kind="test.cp", title="With checkpoint", resumable=True), flaky
        )
        await h3.wait()
        await tm.flush()
        await db.execute(
            "UPDATE tasks SET status='interrupted', checkpoint_json='{broken' WHERE id=?", (h3.id,)
        )
        tm._entries.pop(h3.id)
        with pytest.raises(JarvisError, match="damaged"):
            await tm.resume_task(h3.id)
        bad = await tm.repo.get(h3.id)
        assert bad.status is S.FAILED and "again from the beginning" in (bad.error.hint or "")

        # administrator tasks are never resumed automatically
        tm.register_resumer("test.admin", lambda s, c: asyncio.sleep(0, flaky))
        h4 = await tm.submit(
            TaskSpec(kind="test.admin", title="Install", resource_class="elevated"), hard
        )
        await h4.wait()
        with pytest.raises(JarvisError, match="never resumed automatically"):
            await tm.retry(h4.id)
    finally:
        await tm.shutdown()
        await db.close()


async def test_tool_resume_is_untrusted_and_asked_again() -> None:
    """A resumed media task goes through the executor again as UNTRUSTED (fresh permission
    checks and approval for anything that changes files)."""
    ex = object.__new__(ToolExecutor)
    ex.registry = type("R", (), {"get": staticmethod(lambda name: object())})()
    seen = {}

    async def execute(call, ctx):
        seen["call"], seen["ctx"] = call, ctx
        return ToolResult(
            call_id="c", tool=call.tool, status="ok", output={"outputs": ["C:/x/talk.srt"]}
        )

    ex.execute = execute
    snap = type(
        "Snap", (), {"input": {"tool": "media.subtitles", "args": {"path": "C:/x/talk.mp4"}}}
    )()
    fn = await ToolExecutor.resumer(ex, snap, None)
    ctx = type("Ctx", (), {"task_id": "t9", "cancel": None, "progress": lambda *a: None,
                           "wait_if_paused": None})()  # fmt: skip
    out = await fn(ctx)
    assert out == {"output": {"outputs": ["C:/x/talk.srt"]}}
    assert seen["call"].tool == "media.subtitles" and seen["call"].args == {"path": "C:/x/talk.mp4"}
    assert seen["ctx"].origin is TrustLevel.UNTRUSTED and seen["ctx"].task_id == "t9"
    bad = type("Snap", (), {"input": {"tool": "fs.delete", "args": {"paths": ["C:/x"]}}})()
    assert await ToolExecutor.resumer(ex, bad, None) is None  # only tools with their own checkpoint
    json.dumps(out)
