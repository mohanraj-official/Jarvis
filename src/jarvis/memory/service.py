"""MemoryService (docs/09 M08): memories, suggestions, projects, unified search, the prompt
section, export and delete-all. Everything stays in the local SQLite database.

Trust: memories the user wrote (or accepted) are the user's own words and act as standing
instructions in chat, but they are text in the prompt — they never change what needs
permission (docs/12). Document text is untrusted content.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.memory import (
    MemoryCreate,
    MemoryItem,
    MemoryKind,
    MemorySource,
    MemoryStats,
    MemoryUpdate,
    Project,
    SearchHit,
    Suggestion,
)
from jarvis.core.clock import from_iso, utc_now
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.data.db import Database
from jarvis.data.repos.documents import DocumentRepository
from jarvis.data.repos.memories import MemoryRepository
from jarvis.data.repos.projects import ProjectRepository
from jarvis.memory import export as exp
from jarvis.memory.indexer import DocumentIndexer
from jarvis.memory.retrieval import (
    STANDING_KINDS,
    bm25_score,
    fts_all,
    fts_any,
    prompt_section,
    recency_boost,
    select_for_prompt,
)
from jarvis.memory.suggestions import asks_about_memory

log = logging.getLogger(__name__)

SOURCE_WEIGHT = {"memory": 1.0, "document": 0.9, "message": 0.8}
FTS_TABLES = ("memories_fts", "chunks_fts")


def _validation(exc: ValidationError) -> JarvisError:
    first = exc.errors()[0]
    field = ".".join(str(p) for p in first.get("loc", ())) or "value"
    return JarvisError.of(ErrorCode.VALIDATION, f"{field.capitalize()}: {first.get('msg')}.")


def _db_bytes(path: Path) -> int:
    total = 0
    for p in (path, Path(str(path) + "-wal")):
        if p.exists():
            total += p.stat().st_size
    return total


class MemoryService:
    def __init__(
        self,
        db: Database,
        bus: EventBus,
        store: SettingsStore,
        indexer: DocumentIndexer,
    ) -> None:
        self.db = db
        self.bus = bus
        self.store = store
        self.repo = MemoryRepository(db)
        self.projects = ProjectRepository(db)
        self.docs = DocumentRepository(db)
        self.indexer = indexer

    @property
    def settings(self):
        return self.store.current.memory

    def _changed(self, what: str, **data: Any) -> None:
        self.bus.publish("memory.changed", {"what": what, **data})

    # -- memories (FR-MEM-001) -------------------------------------------------------------
    async def add(self, item: MemoryCreate | dict[str, Any], *, source: MemorySource) -> MemoryItem:
        try:
            item = item if isinstance(item, MemoryCreate) else MemoryCreate.model_validate(item)
        except ValidationError as exc:
            raise _validation(exc) from None
        source = MemorySource(source)
        saved = await self.repo.add(
            kind=item.kind, title=item.title, content=item.content, source=source,
            pinned=item.pinned, project_id=item.project_id,
        )  # fmt: skip
        self._changed("memory", id=saved.id)
        return saved

    async def get(self, mid: str) -> MemoryItem:
        item = await self.repo.get(mid)
        if item is None and 4 <= len(mid) < 32:
            found = await self.repo.find_prefix(mid)
            item = found[0] if len(found) == 1 else None
        if item is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "That memory does not exist (any more).")
        return item

    async def update(self, mid: str, patch: MemoryUpdate | dict[str, Any]) -> MemoryItem:
        try:
            patch = patch if isinstance(patch, MemoryUpdate) else MemoryUpdate.model_validate(patch)
        except ValidationError as exc:
            raise _validation(exc) from None
        item = await self.get(mid)
        updated = await self.repo.update(item.id, patch.model_dump(exclude_none=True))
        assert updated is not None
        self._changed("memory", id=item.id)
        return updated

    async def delete(self, mid: str) -> MemoryItem:
        item = await self.get(mid)
        await self.repo.delete(item.id)
        self._changed("memory", id=item.id, deleted=True)
        return item

    async def list(
        self, kinds: set[MemoryKind] | None = None, limit: int = 500
    ) -> list[MemoryItem]:
        return await self.repo.list(kinds, limit=limit)

    # -- suggestions (FR-MEM-003) ----------------------------------------------------------
    async def suggest(
        self,
        item: MemoryCreate | dict[str, Any],
        *,
        origin_message_id: str | None = None,
        conversation_id: str | None = None,
    ) -> Suggestion | None:
        """A pending suggestion; nothing is remembered until the user accepts it. ``None`` if
        the same thing is already remembered or already suggested."""
        try:
            item = item if isinstance(item, MemoryCreate) else MemoryCreate.model_validate(item)
        except ValidationError as exc:
            raise _validation(exc) from None
        if await self.repo.pending_duplicate(item.title, item.content):
            return None
        s = await self.repo.add_suggestion(
            kind=item.kind, title=item.title, content=item.content,
            origin_message_id=origin_message_id, conversation_id=conversation_id,
        )  # fmt: skip
        self._changed("suggestion", id=s.id)
        return s

    async def suggestions(self, status: str | None = "pending") -> list[Suggestion]:
        return await self.repo.suggestions(status)

    async def get_suggestion(self, sid: str) -> Suggestion:
        s = await self.repo.get_suggestion(sid)
        if s is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "That suggestion does not exist.")
        return s

    async def accept(self, sid: str, edited: dict[str, Any] | None = None) -> MemoryItem:
        s = await self.get_suggestion(sid)
        if s.status != "pending":
            raise JarvisError.of(ErrorCode.CONFLICT, f"This suggestion was already {s.status}.")
        data = {"kind": s.kind, "title": s.title, "content": s.content, **(edited or {})}
        item = await self.add(data, source=MemorySource.ASSISTANT_ACCEPTED)
        await self.repo.set_suggestion(sid, "accepted", item.id)
        self._changed("suggestion", id=sid)
        return item

    async def reject(self, sid: str) -> None:
        s = await self.get_suggestion(sid)
        if s.status == "pending":
            await self.repo.set_suggestion(sid, "rejected")
            self._changed("suggestion", id=sid)

    # -- search (FR-MEM-002) ---------------------------------------------------------------
    async def search(
        self,
        query: str,
        kinds: set[MemoryKind] | None = None,
        limit: int = 10,
        sources: set[str] | None = None,
    ) -> list[SearchHit]:
        """Memories, conversations and indexed documents, best first.

        Results containing every word come first; when there are fewer than ``limit``, results
        containing *any* meaningful word follow (a question such as "which dataframe library do
        I prefer" has words the memory does not; measured with scripts/eval_memory_search.py)."""
        sources = sources or {"memory", "message", "document"}
        hits: list[SearchHit] = []
        seen: set[tuple[str, str]] = set()
        for match, weight in ((fts_all(query), 1.0), (fts_any(query), 0.6)):
            if match is None or len(hits) >= limit:
                continue
            for h in await self._search_once(match, kinds, limit, sources):
                if (h.source, h.id) not in seen:
                    seen.add((h.source, h.id))
                    h.score = round(h.score * weight, 4)
                    hits.append(h)
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]

    async def _search_once(
        self, match: str, kinds: set[MemoryKind] | None, limit: int, sources: set[str]
    ) -> list[SearchHit]:
        now = utc_now()
        raw: dict[str, list[SearchHit]] = {}
        if "memory" in sources:
            raw["memory"] = [
                SearchHit(source="memory", id=m.id, title=m.title, snippet=snip,
                          score=bm25_score(rank), kind=m.kind.value, when=m.updated_at)
                for m, rank, snip in await self.repo.search(match, kinds, limit=limit * 2)
            ]  # fmt: skip
        if "message" in sources and not kinds:
            rows = await self.db.fetchall(
                "SELECT m.id, m.conversation_id, m.role, m.created_at, c.title,"
                " bm25(messages_fts) AS rank, snippet(messages_fts, 0, '[', ']', '…', 16) AS snip"
                " FROM messages_fts JOIN messages m ON m.rowid = messages_fts.rowid"
                " JOIN conversations c ON c.id = m.conversation_id"
                " WHERE messages_fts MATCH ? AND m.superseded = 0 ORDER BY rank LIMIT ?",
                (match, limit * 2),
            )
            raw["message"] = [
                SearchHit(source="message", id=r["id"], title=r["title"], snippet=r["snip"],
                          score=bm25_score(r["rank"]), conversation_id=r["conversation_id"],
                          kind=r["role"], when=from_iso(r["created_at"]))
                for r in rows
            ]  # fmt: skip
        if "document" in sources and not kinds:
            raw["document"] = [
                SearchHit(source="document", id=r["id"], title=Path(r["path"]).name,
                          snippet=r["snip"], score=bm25_score(r["rank"]), path=r["path"],
                          when=from_iso(r["indexed_at"]) if r["indexed_at"] else None)
                for r in await self.docs.search(match, limit=limit * 2)
            ]  # fmt: skip
        hits: list[SearchHit] = []
        for source, items in raw.items():
            if not items:
                continue
            top = max(h.score for h in items) or 1.0
            for h in items:
                h.score = round(
                    h.score / top * SOURCE_WEIGHT[source] * recency_boost(h.when, now), 4
                )
                hits.append(h)
        return hits

    # -- prompt (FR-MEM-004) ---------------------------------------------------------------
    async def relevant_for_prompt(
        self, text: str, budget_tokens: int | None = None
    ) -> list[MemoryItem]:
        if not self.settings.enabled:
            return []
        budget = self.settings.prompt_budget_tokens if budget_tokens is None else budget_tokens
        if budget <= 0:
            return []
        standing = await self.repo.list(set(STANDING_KINDS), limit=60)
        pinned = [m for m in await self.repo.list(limit=60) if m.pinned]
        relevant: list[MemoryItem] = []
        if asks_about_memory(text):
            relevant = await self.repo.list(limit=40)
        else:
            q = fts_any(text)
            if q:
                others = {MemoryKind.FACT, MemoryKind.NOTE, MemoryKind.PROJECT}
                relevant = [m for m, _r, _s in await self.repo.search(q, others, limit=8)]
        chosen = select_for_prompt(pinned + standing, relevant, budget)
        await self.repo.touch([m.id for m in chosen])
        return chosen

    async def prompt_text(self, text: str) -> tuple[str, list[str]]:
        """(system-prompt section, memory ids used)."""
        items = await self.relevant_for_prompt(text)
        return prompt_section(items), [m.id for m in items]

    # -- projects (FR-MEM-005) -------------------------------------------------------------
    async def list_projects(self) -> list[Project]:
        return await self.projects.list()

    async def create_project(
        self, name: str, root_path: str | None = None, description: str | None = None
    ) -> Project:
        name = (name or "").strip()
        if not name or len(name) > 80:
            raise JarvisError.of(
                ErrorCode.VALIDATION, "A project needs a name (up to 80 characters)."
            )
        if await self.projects.by_name(name):
            raise JarvisError.of(ErrorCode.CONFLICT, f"A project called “{name}” already exists.")
        p = await self.projects.add(name, (root_path or "").strip() or None,
                                    (description or "").strip() or None)  # fmt: skip
        self._changed("project", id=p.id)
        return p

    async def update_project(
        self, pid: str, *, name: str, root_path: str | None, description: str | None
    ) -> Project:
        name = (name or "").strip()
        if not name or len(name) > 80:
            raise JarvisError.of(
                ErrorCode.VALIDATION, "A project needs a name (up to 80 characters)."
            )
        other = await self.projects.by_name(name)
        if other and other.id != pid:
            raise JarvisError.of(ErrorCode.CONFLICT, f"A project called “{name}” already exists.")
        p = await self.projects.update(pid, name=name, root_path=(root_path or "").strip() or None,
                                       description=(description or "").strip() or None)  # fmt: skip
        if p is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "That project does not exist.")
        self._changed("project", id=pid)
        return p

    async def delete_project(self, pid: str) -> None:
        """Deletes the project and its project memories; conversations and locations stay
        (their link is cleared)."""
        await self.projects.delete(pid)
        self._changed("project", id=pid, deleted=True)

    async def link_conversation(self, cid: str, pid: str | None) -> None:
        await self.projects.link_conversation(cid, pid)
        if pid:
            await self.projects.touch(pid)
        self._changed("project", id=pid)

    async def project_conversations(self, pid: str) -> list[tuple[str, str]]:
        return await self.projects.conversations(pid)

    async def link_workspace(self, ws_id: str, pid: str | None) -> None:
        await self.projects.link_workspace(ws_id, pid)

    # -- stats, export, delete-all (FR-MEM-007) ---------------------------------------------
    async def stats(self) -> MemoryStats:
        docs, chunks = await self.docs.counts()
        pending = len(await self.repo.suggestions("pending", limit=10_000))
        size = await asyncio.to_thread(_db_bytes, Path(self.db.path))
        return MemoryStats(
            memories=await self.repo.count(), pending_suggestions=pending, documents=docs,
            chunks=chunks, projects=len(await self.projects.list()), database_bytes=size,
        )  # fmt: skip

    async def export(self, dest: Path) -> list[Path]:
        memories = await self.repo.list(limit=1_000_000)
        projects = await self.projects.list()
        folders = [f.path for f in await self.docs.folders()]
        now = utc_now().astimezone()
        data = exp.build_json(memories, projects, folders, now)
        md = exp.build_markdown(memories, projects, folders, now)
        return await asyncio.to_thread(exp.write_export, Path(dest), data, md, now)

    async def delete_all(self, *, include_documents: bool = True) -> dict[str, int]:
        """Hard-delete every memory, suggestion and project (and, by default, the document
        index), rebuild the FTS indexes so no text survives in their shadow tables, then
        VACUUM the database file. Conversations are not touched (delete those in chat)."""
        before = await self.stats()
        for fid in list(self.indexer._running):
            await self.indexer.pause(fid)
        async with self.db.transaction() as tx:
            await tx.execute("DELETE FROM memory_suggestions")
            await tx.execute("DELETE FROM memories")
            await tx.execute("UPDATE conversations SET project_id=NULL")
            await tx.execute("UPDATE workspaces SET project_id=NULL")
            await tx.execute("DELETE FROM projects")
            if include_documents:
                await tx.execute("DELETE FROM document_chunks")
                await tx.execute("DELETE FROM documents")
                await tx.execute("DELETE FROM indexed_folders")
            tables = FTS_TABLES if include_documents else ("memories_fts",)
            for table in tables:
                await tx.execute(f"INSERT INTO {table}({table}) VALUES ('rebuild')")  # noqa: S608
        await self.db.execute("VACUUM")
        # In WAL mode the vacuumed pages sit in the -wal file: write them back and truncate it,
        # so deleted text does not linger on disk.
        await self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self._changed("all", deleted=True)
        return {
            "memories": before.memories,
            "suggestions": before.pending_suggestions,
            "projects": before.projects,
            "documents": before.documents if include_documents else 0,
        }
