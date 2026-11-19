"""Phase 8 integration tests (prompt 08 §14): memory service on a real migrated database,
document indexing of a fixture folder (txt/md/code/pdf/docx), change detection, resume after
interruption, unified search, export, and delete-all leaving no rows or text behind."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tasks import TaskState
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.data.db import Database
from jarvis.data.repos.conversations import ConversationRepository
from jarvis.data.repos.documents import DocumentRepository
from jarvis.memory import extractors
from jarvis.memory import indexer as indexer_mod
from jarvis.memory.indexer import DocumentIndexer
from jarvis.memory.service import MemoryService
from jarvis.security.service import SecurityService
from jarvis.tasks.manager import TaskManager

pytestmark = pytest.mark.integration


def make_pdf(path: Path, text: str) -> None:
    content = f"BT /F1 18 Tf 72 700 Td ({text}) Tj ET".encode()
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n" % len(content) + content + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj" % i + body + b"endobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))


def make_docx(path: Path, *paragraphs: str) -> None:
    from docx import Document

    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Budget"
    table.rows[0].cells[1].text = "4200 rupees"
    doc.save(str(path))


class Env:
    pass


@pytest.fixture
async def env(paths: AppPaths, db: Database, tmp_path: Path):
    e = Env()
    e.db = db
    e.bus = EventBus()
    e.bus.attach_loop(asyncio.get_running_loop())
    e.tasks = TaskManager(e.bus, None)
    await e.tasks.start()
    store = SettingsStore(paths.settings_file)
    store.load()
    e.store = store
    e.sec = SecurityService(db, e.bus, paths)
    await e.sec.start()
    e.root = tmp_path / "Docs"
    (e.root / "notes").mkdir(parents=True)
    (e.root / "node_modules" / "pkg").mkdir(parents=True)
    await e.sec.add_workspace(str(e.root), "read", "Docs")
    e.outside = tmp_path / "Elsewhere"
    e.outside.mkdir()
    e.indexer = DocumentIndexer(DocumentRepository(db), e.tasks, e.bus, e.sec.guard)
    await e.indexer.start()
    e.mem = MemoryService(db, e.bus, store, e.indexer)
    e.convs = ConversationRepository(db)
    yield e
    await e.tasks.shutdown()


def fixture_folder(root: Path) -> None:
    (root / "readme.md").write_text("# Garden plan\nPlant tomatoes in March.", encoding="utf-8")
    (root / "notes" / "todo.txt").write_text(
        "Renew passport before the Goa trip.", encoding="utf-8"
    )
    (root / "notes" / "script.py").write_text(
        "def kingfisher():\n    return 42\n", encoding="utf-8"
    )
    make_pdf(root / "report.pdf", "Quarterly zebrafish report")
    make_docx(root / "letter.docx", "Dear landlord, the geyser is broken.")
    (root / "notes" / "fake.txt").write_bytes(b"\x00\x01\x02binary")
    (root / ".env").write_text("API_KEY=supersecretvalue", encoding="utf-8")
    (root / "notes" / "photo.jpg").write_bytes(b"\xff\xd8\xff")
    (root / "node_modules" / "pkg" / "index.js").write_text("module.exports = 1", encoding="utf-8")
    (root / "broken.pdf").write_bytes(b"%PDF-1.4 this is not really a pdf")


async def run_index(e, fid: str, **kw) -> dict:
    tid = await e.indexer.index_folder(fid, **kw)
    snap = await e.tasks.wait(tid)
    assert snap.status is TaskState.SUCCEEDED, snap.error
    return snap.result


# -- memories ---------------------------------------------------------------------------------
async def test_crud_validation_and_events(env) -> None:
    seen = []
    env.bus.subscribe("memory.changed", lambda ev: seen.append(ev.payload["what"]))
    item = await env.mem.add({"kind": "note", "title": "Wi-Fi", "content": "Router in the hall"},
                             source="user")  # fmt: skip
    assert (await env.mem.get(item.id[:8])).id == item.id  # short ids work
    updated = await env.mem.update(
        item.id, {"content": "Router moved to the study", "pinned": True}
    )
    assert updated.pinned and updated.content == "Router moved to the study"
    assert updated.updated_at >= item.updated_at
    with pytest.raises(JarvisError) as ei:
        await env.mem.add({"title": "x" * 121, "content": "c"}, source="user")
    assert ei.value.info.code == ErrorCode.VALIDATION
    with pytest.raises(JarvisError):
        await env.mem.update(item.id, {"content": "   "})
    await env.mem.delete(item.id)
    with pytest.raises(JarvisError) as ei:
        await env.mem.get(item.id)
    assert ei.value.info.code == ErrorCode.NOT_FOUND
    await asyncio.sleep(0.05)
    assert seen.count("memory") == 3


async def test_suggestion_lifecycle(env) -> None:
    s = await env.mem.suggest({"kind": "preference", "title": "Tea", "content": "Likes masala tea"})
    assert s is not None and s.status == "pending"
    assert await env.mem.suggest({"title": "Tea again", "content": "likes MASALA tea"}) is None
    assert [x.id for x in await env.mem.suggestions()] == [s.id]
    item = await env.mem.accept(s.id)
    assert item.source == "assistant_accepted" and item.kind == "preference"
    with pytest.raises(JarvisError) as ei:
        await env.mem.accept(s.id)
    assert ei.value.info.code == ErrorCode.CONFLICT
    assert await env.mem.suggest({"title": "Tea", "content": "Likes masala tea"}) is None  # saved
    s2 = await env.mem.suggest({"title": "Coffee", "content": "Hates coffee"})
    await env.mem.reject(s2.id)
    assert (await env.mem.get_suggestion(s2.id)).status == "rejected"
    assert await env.mem.suggestions() == []
    assert len(await env.mem.list()) == 1


async def test_relevant_for_prompt(env) -> None:
    instr = await env.mem.add({"kind": "instruction", "title": "Brief",
                               "content": "Answer in at most three sentences"}, source="user")  # fmt: skip
    laptop = await env.mem.add({"kind": "fact", "title": "Laptop",
                                "content": "Lenovo 83UR with 16 GB RAM"}, source="user")  # fmt: skip
    pinned = await env.mem.add({"kind": "note", "title": "Name", "content": "Call him Mohan",
                                "pinned": True}, source="user")  # fmt: skip
    ids = [m.id for m in await env.mem.relevant_for_prompt("What is the capital of France?")]
    assert ids == [pinned.id, instr.id]  # standing items only; no unrelated facts
    ids = [m.id for m in await env.mem.relevant_for_prompt("Is my Lenovo fast enough?")]
    assert laptop.id in ids and instr.id in ids
    ids = [m.id for m in await env.mem.relevant_for_prompt("What do you remember about me?")]
    assert set(ids) == {instr.id, laptop.id, pinned.id}
    assert await env.mem.relevant_for_prompt("Lenovo", budget_tokens=0) == []
    env.store.update({"memory": {"enabled": False}})
    assert await env.mem.relevant_for_prompt("Lenovo") == []
    assert (await env.mem.get(laptop.id)).last_used_at is not None


async def test_unified_search_with_sources(env) -> None:
    await env.mem.add(
        {"kind": "fact", "title": "Car", "content": "Drives a red Swift"}, source="user"
    )
    conv = await env.convs.create("Trip planning", "balanced")
    msg = await env.convs.add_message(conv.id, "user", "Book the red Swift for the Ooty trip")
    fixture_folder(env.root)
    folder = await env.indexer.add_folder(str(env.root))
    (env.root / "swift.md").write_text("Service the red Swift in June.", encoding="utf-8")
    await run_index(env, folder.id)
    hits = await env.mem.search("red swift")
    assert {h.source for h in hits} == {"memory", "message", "document"}
    assert hits[0].source == "memory"
    m = next(h for h in hits if h.source == "message")
    assert m.id == msg.id and m.conversation_id == conv.id and m.title == "Trip planning"
    d = next(h for h in hits if h.source == "document")
    assert d.path.endswith("swift.md") and "[swift]" in d.snippet.lower()
    assert await env.mem.search('swift" OR "x') is not None  # FTS syntax is plain text
    assert await env.mem.search("   ") == []
    only = await env.mem.search("swift", sources={"document"})
    assert {h.source for h in only} == {"document"}


# -- documents ----------------------------------------------------------------------------------
async def test_index_fixture_folder(env) -> None:
    fixture_folder(env.root)
    folder = await env.indexer.add_folder(str(env.root))
    result = await run_index(env, folder.id)
    docs = {Path(d.path).name: d for d in await env.mem.docs.documents()}
    assert set(docs) == {"readme.md", "todo.txt", "script.py", "report.pdf", "letter.docx",
                         "fake.txt", "broken.pdf"}  # fmt: skip
    # .env (secret), photo.jpg (not text) and node_modules are never even opened
    for name in ("readme.md", "todo.txt", "script.py", "report.pdf", "letter.docx"):
        assert docs[name].status == "indexed" and docs[name].chunks >= 1, name
    assert docs["fake.txt"].status == "skipped" and "binary" in docs["fake.txt"].error
    assert docs["broken.pdf"].status == "failed" and "PDF" in docs["broken.pdf"].error
    assert result["indexed"] == 5 and result["skipped"] == 1 and result["failed"] == 1
    f = await env.mem.docs.folder(folder.id)
    assert f.status == "done" and f.files_total == 7 and f.files_done == 7 and f.checkpoint is None
    assert (f.files_indexed, f.files_skipped, f.files_failed) == (5, 1, 1)
    for word, name in (("zebrafish", "report.pdf"), ("geyser", "letter.docx"),
                       ("rupees", "letter.docx"), ("kingfisher", "script.py"),
                       ("passport", "todo.txt")):  # fmt: skip
        hits = await env.mem.search(word, sources={"document"})
        assert hits and hits[0].path.endswith(name), word
    assert await env.mem.search("supersecretvalue") == []


async def test_encrypted_pdf_is_reported(env, tmp_path) -> None:
    from pypdf import PdfReader, PdfWriter

    plain = tmp_path / "plain.pdf"
    make_pdf(plain, "Secret salary letter")
    w = PdfWriter()
    for page in PdfReader(str(plain)).pages:
        w.add_page(page)
    w.encrypt("pw")
    with (env.root / "locked.pdf").open("wb") as fh:
        w.write(fh)
    folder = await env.indexer.add_folder(str(env.root))
    await run_index(env, folder.id)
    (doc,) = await env.mem.docs.documents()
    assert doc.status == "failed" and "password" in doc.error


async def test_change_detection(env, monkeypatch) -> None:
    fixture_folder(env.root)
    folder = await env.indexer.add_folder(str(env.root))
    await run_index(env, folder.id)
    calls = []
    real = extractors.extract
    monkeypatch.setattr(indexer_mod, "extract", lambda p: calls.append(p.name) or real(p))
    second = await run_index(env, folder.id)
    assert calls == [] and second["unchanged"] == 5 and second["indexed"] == 0
    todo = env.root / "notes" / "todo.txt"
    await asyncio.sleep(0.01)
    todo.write_text("Renew passport and book the Hampi homestay.", encoding="utf-8")
    (env.root / "readme.md").unlink()
    third = await run_index(env, folder.id)
    assert calls == ["todo.txt"] and third["indexed"] == 1 and third["removed"] == 1
    assert await env.mem.search("hampi", sources={"document"})
    assert await env.mem.search("tomatoes", sources={"document"}) == []


async def test_resume_after_interruption(env, monkeypatch) -> None:
    for i in range(12):
        (env.root / f"note{i:02d}.txt").write_text(
            f"note number {i} about otters", encoding="utf-8"
        )
    folder = await env.indexer.add_folder(str(env.root))
    monkeypatch.setattr(indexer_mod, "BATCH", 1)
    real = extractors.extract
    calls: list[str] = []

    def slow(p):
        calls.append(p.name)
        time.sleep(0.05)
        return real(p)

    monkeypatch.setattr(indexer_mod, "extract", slow)
    tid = await env.indexer.index_folder(folder.id)
    for _ in range(200):
        if len(calls) >= 4:
            break
        await asyncio.sleep(0.02)
    await env.indexer.pause(folder.id)  # stops the task; the checkpoint stays
    snap = await env.tasks.wait(tid)
    assert snap.status is TaskState.CANCELLED
    f = await env.mem.docs.folder(folder.id)
    assert f.status == "paused" and f.checkpoint and 3 <= f.files_done < 12
    done_before = list(calls)
    calls.clear()
    # A restart: the indexer marks interrupted runs as paused, then the user resumes.
    await env.mem.docs.update_folder(folder.id, status="indexing")
    await DocumentIndexer(env.mem.docs, env.tasks, env.bus, env.sec.guard).start()
    assert (await env.mem.docs.folder(folder.id)).status == "paused"
    await run_index(env, folder.id)
    assert not set(calls) & set(done_before[:-1])  # finished files are not redone
    assert len(await env.mem.docs.documents()) == 12
    f = await env.mem.docs.folder(folder.id)
    assert f.status == "done" and f.files_indexed == 12


async def test_only_authorised_folders_and_limits(env, monkeypatch) -> None:
    with pytest.raises(JarvisError) as ei:
        await env.indexer.add_folder(str(env.outside))
    assert ei.value.info.code == ErrorCode.PERMISSION_DENIED
    monkeypatch.setattr(extractors, "MAX_FILE_BYTES", 10)
    (env.root / "big.txt").write_text("x" * 100, encoding="utf-8")
    folder = await env.indexer.add_folder(str(env.root))
    await run_index(env, folder.id)
    (doc,) = await env.mem.docs.documents()
    assert doc.status == "skipped" and "larger than" in doc.error


# -- export and delete-all ------------------------------------------------------------------------
async def test_export(env, tmp_path) -> None:
    await env.mem.add({"kind": "preference", "title": "Pandas", "content": "Prefers pandas"},
                      source="user")  # fmt: skip
    await env.mem.create_project("Thesis", str(env.root), "Final-year thesis")
    files = await env.mem.export(tmp_path / "out")
    data = json.loads(files[0].read_text(encoding="utf-8"))
    assert (
        data["format"] == "jarvis-memory-export"
        and data["memories"][0]["content"] == "Prefers pandas"
    )
    assert data["projects"][0]["name"] == "Thesis"
    assert "Prefers pandas" in files[1].read_text(encoding="utf-8")


async def test_projects(env) -> None:
    p = await env.mem.create_project("Thesis", str(env.root))
    with pytest.raises(JarvisError) as ei:
        await env.mem.create_project("thesis")
    assert ei.value.info.code == ErrorCode.CONFLICT
    conv = await env.convs.create("Chapter 2", "balanced")
    await env.mem.link_conversation(conv.id, p.id)
    assert await env.mem.project_conversations(p.id) == [(conv.id, "Chapter 2")]
    ws = (await env.sec.workspaces())[0]
    await env.mem.link_workspace(ws.id, p.id)
    await env.mem.add({"kind": "project", "title": "Thesis topic", "content": "Fish behaviour",
                       "project_id": p.id}, source="user")  # fmt: skip
    await env.mem.delete_project(p.id)
    assert await env.mem.list_projects() == []
    assert await env.mem.list() == []  # project memories go with the project
    assert (await env.convs.get(conv.id)) is not None  # conversations stay


async def test_delete_all_leaves_no_rows_or_text(env, paths) -> None:
    await env.mem.add({"kind": "fact", "title": "Unique", "content": "quokkaunicorn lives here"},
                      source="user")  # fmt: skip
    await env.mem.suggest({"title": "Other", "content": "narwhalpenguin suggestion"})
    await env.mem.create_project("Proj")
    (env.root / "doc.txt").write_text("axolotlmarmot document text", encoding="utf-8")
    folder = await env.indexer.add_folder(str(env.root))
    await run_index(env, folder.id)
    stats = await env.mem.stats()
    assert (stats.memories, stats.pending_suggestions, stats.documents, stats.projects) == (
        1,
        1,
        1,
        1,
    )
    counts = await env.mem.delete_all()
    assert counts == {"memories": 1, "suggestions": 1, "projects": 1, "documents": 1}
    for table in ("memories", "memory_suggestions", "projects", "documents", "document_chunks",
                  "indexed_folders", "memories_fts_docsize", "chunks_fts_docsize"):  # fmt: skip
        row = await env.db.fetchone(f"SELECT COUNT(*) AS n FROM {table}")
        assert row["n"] == 0, table
    for table in ("memories_fts_data", "chunks_fts_data"):
        rows = await env.db.fetchall(f"SELECT block FROM {table}")
        blob = b"".join(bytes(r["block"] or b"") for r in rows)
        assert b"quokka" not in blob and b"axolotl" not in blob
    raw = Path(paths.database_file).read_bytes()
    wal = Path(str(paths.database_file) + "-wal")
    raw += wal.read_bytes() if wal.exists() else b""
    for secret in (b"quokkaunicorn", b"narwhalpenguin", b"axolotlmarmot"):
        assert secret not in raw, secret
    assert await env.mem.search("quokkaunicorn") == []
