"""Undo journals for file batches (FR-SYS-006).

A reversible tool (move, rename, copy) records what it did, operation by operation, as it goes;
a cancelled or failed batch still leaves an accurate journal of the part that was done. Undo
runs the operations backwards through the ``fs.undo`` tool (so it is itself previewed, approved
and audited) and never overwrites anything: an entry whose original place is taken again is
skipped and reported.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from jarvis.core.clock import from_iso, to_iso, utc_now
from jarvis.core.ids import new_id
from jarvis.data.db import Database

Op = Literal["move", "copy", "mkdir"]


class JournalEntry(BaseModel):
    op: Op
    source: str | None = None  # where it was (move) / copied from (copy)
    target: str  # where it is now


class Journal(BaseModel):
    id: str
    tool: str
    summary: str
    entries: list[JournalEntry]
    status: str = "done"
    created_at: str = ""
    undone_at: str | None = None


@dataclass
class JournalWriter:
    """Collects entries during a batch; ``save()`` once at the end (also after a failure)."""

    store: UndoStore
    tool: str
    call_id: str | None
    entries: list[JournalEntry] = field(default_factory=list)

    def add(self, op: Op, target: str, source: str | None = None) -> None:
        self.entries.append(JournalEntry(op=op, source=source, target=target))

    async def save(self, summary: str) -> str | None:
        if not self.entries:
            return None
        return await self.store.add(self.tool, self.call_id, summary, self.entries)


class UndoStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def writer(self, tool: str, call_id: str | None) -> JournalWriter:
        return JournalWriter(self, tool, call_id)

    async def add(
        self, tool: str, call_id: str | None, summary: str, entries: list[JournalEntry]
    ) -> str:
        jid = new_id()
        await self.db.execute(
            "INSERT INTO undo_journal(id, tool_call_id, tool, summary, entries_json, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (
                jid,
                call_id,
                tool,
                summary,
                json.dumps([e.model_dump() for e in entries], ensure_ascii=False),
                to_iso(utc_now()),
            ),
        )
        return jid

    async def get(self, jid: str) -> Journal | None:
        r = await self.db.fetchone("SELECT * FROM undo_journal WHERE id=?", (jid,))
        if r is None:
            return None
        return Journal(
            id=r["id"],
            tool=r["tool"],
            summary=r["summary"],
            entries=[JournalEntry(**e) for e in json.loads(r["entries_json"])],
            status=r["status"],
            created_at=r["created_at"],
            undone_at=r["undone_at"],
        )

    async def for_call(self, call_id: str) -> Journal | None:
        r = await self.db.fetchone("SELECT id FROM undo_journal WHERE tool_call_id=?", (call_id,))
        return await self.get(r["id"]) if r else None

    async def mark(self, jid: str, status: str) -> None:
        await self.db.execute(
            "UPDATE undo_journal SET status=?, undone_at=? WHERE id=?",
            (status, to_iso(utc_now()), jid),
        )

    async def recent(self, limit: int = 20) -> list[Journal]:
        rows = await self.db.fetchall(
            "SELECT id FROM undo_journal ORDER BY created_at DESC LIMIT ?", (limit,)
        )
        return [j for r in rows if (j := await self.get(r["id"])) is not None]


def age_hours(j: Journal) -> float:
    return (utc_now() - from_iso(j.created_at)).total_seconds() / 3600 if j.created_at else 0.0
