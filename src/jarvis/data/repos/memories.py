"""Persistence for memories and memory suggestions (FTS5 kept in sync by triggers)."""

from __future__ import annotations

import sqlite3
from typing import Any

from jarvis.contracts.memory import MemoryItem, MemoryKind, MemorySource, Suggestion
from jarvis.core.clock import from_iso, to_iso, utc_now
from jarvis.core.ids import new_id
from jarvis.data.db import Database

_COLS = "id, kind, title, content, source, pinned, project_id, created_at, updated_at, last_used_at"
_SCOLS = (
    "id, kind, title, content, status, origin_message_id, conversation_id, memory_id, created_at"
)


def _item(row: sqlite3.Row) -> MemoryItem:
    return MemoryItem(
        id=row["id"],
        kind=MemoryKind(row["kind"]),
        title=row["title"],
        content=row["content"],
        source=MemorySource(row["source"]),
        pinned=bool(row["pinned"]),
        project_id=row["project_id"],
        created_at=from_iso(row["created_at"]),
        updated_at=from_iso(row["updated_at"]),
        last_used_at=from_iso(row["last_used_at"]) if row["last_used_at"] else None,
    )


def _suggestion(row: sqlite3.Row) -> Suggestion:
    return Suggestion(
        id=row["id"],
        kind=MemoryKind(row["kind"]),
        title=row["title"],
        content=row["content"],
        status=row["status"],
        origin_message_id=row["origin_message_id"],
        conversation_id=row["conversation_id"],
        memory_id=row["memory_id"],
        created_at=from_iso(row["created_at"]),
    )


class MemoryRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # -- memories --------------------------------------------------------------------------
    async def add(
        self,
        *,
        kind: MemoryKind,
        title: str,
        content: str,
        source: MemorySource,
        pinned: bool = False,
        project_id: str | None = None,
    ) -> MemoryItem:
        now = to_iso(utc_now())
        mid = new_id()
        await self.db.execute(
            f"INSERT INTO memories({_COLS}) VALUES (?,?,?,?,?,?,?,?,?,NULL)",  # noqa: S608
            (mid, kind.value, title, content, source.value, int(pinned), project_id, now, now),
        )
        item = await self.get(mid)
        assert item is not None
        return item

    async def get(self, mid: str) -> MemoryItem | None:
        row = await self.db.fetchone(f"SELECT {_COLS} FROM memories WHERE id=?", (mid,))  # noqa: S608
        return _item(row) if row else None

    async def find_prefix(self, prefix: str) -> list[MemoryItem]:
        """Ids are shown to the model shortened to 8 characters."""
        rows = await self.db.fetchall(
            f"SELECT {_COLS} FROM memories WHERE id LIKE ? LIMIT 2",  # noqa: S608
            (prefix.replace("%", "").replace("_", "") + "%",),
        )
        return [_item(r) for r in rows]

    async def update(self, mid: str, fields: dict[str, Any]) -> MemoryItem | None:
        allowed = {"kind", "title", "content", "pinned"}
        sets, params = [], []
        for k, v in fields.items():
            if k not in allowed or v is None:
                continue
            sets.append(f"{k}=?")
            params.append(v.value if isinstance(v, MemoryKind) else int(v) if k == "pinned" else v)
        if sets:
            sets.append("updated_at=?")
            params.append(to_iso(utc_now()))
            await self.db.execute(
                f"UPDATE memories SET {', '.join(sets)} WHERE id=?",  # noqa: S608
                (*params, mid),
            )
        return await self.get(mid)

    async def delete(self, mid: str) -> bool:
        return await self.db.execute("DELETE FROM memories WHERE id=?", (mid,)) > 0

    async def list(
        self, kinds: set[MemoryKind] | None = None, *, limit: int = 500, offset: int = 0
    ) -> list[MemoryItem]:
        where, params = "", []
        if kinds:
            where = f"WHERE kind IN ({','.join('?' * len(kinds))})"
            params = [k.value for k in kinds]
        rows = await self.db.fetchall(
            f"SELECT {_COLS} FROM memories {where}"  # noqa: S608
            " ORDER BY pinned DESC, updated_at DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        return [_item(r) for r in rows]

    async def count(self) -> int:
        row = await self.db.fetchone("SELECT COUNT(*) AS n FROM memories")
        return int(row["n"]) if row else 0

    async def search(
        self, match: str, kinds: set[MemoryKind] | None = None, limit: int = 20
    ) -> list[tuple[MemoryItem, float, str]]:
        """(item, bm25 rank, snippet) for an already-sanitised FTS5 query."""
        where, params = "", []
        if kinds:
            where = f" AND m.kind IN ({','.join('?' * len(kinds))})"
            params = [k.value for k in kinds]
        rows = await self.db.fetchall(
            "SELECT m.id, m.kind, m.title, m.content, m.source, m.pinned, m.project_id,"  # noqa: S608
            " m.created_at, m.updated_at, m.last_used_at,"
            " bm25(memories_fts, 2.0, 1.0) AS rank,"
            " snippet(memories_fts, 1, '[', ']', '…', 16) AS snip"
            " FROM memories_fts JOIN memories m ON m.rowid = memories_fts.rowid"
            f" WHERE memories_fts MATCH ?{where} ORDER BY rank LIMIT ?",
            (match, *params, limit),
        )
        return [(_item(r), float(r["rank"]), r["snip"]) for r in rows]

    async def touch(self, ids: list[str]) -> None:
        if ids:
            await self.db.execute(
                f"UPDATE memories SET last_used_at=? WHERE id IN ({','.join('?' * len(ids))})",  # noqa: S608
                (to_iso(utc_now()), *ids),
            )

    # -- suggestions -----------------------------------------------------------------------
    async def add_suggestion(
        self,
        *,
        kind: MemoryKind,
        title: str,
        content: str,
        origin_message_id: str | None,
        conversation_id: str | None,
    ) -> Suggestion:
        sid = new_id()
        await self.db.execute(
            f"INSERT INTO memory_suggestions({_SCOLS}) VALUES (?,?,?,?,'pending',?,?,NULL,?)",  # noqa: S608
            (sid, kind.value, title, content, origin_message_id, conversation_id,
             to_iso(utc_now())),
        )  # fmt: skip
        s = await self.get_suggestion(sid)
        assert s is not None
        return s

    async def get_suggestion(self, sid: str) -> Suggestion | None:
        row = await self.db.fetchone(
            f"SELECT {_SCOLS} FROM memory_suggestions WHERE id=?",  # noqa: S608
            (sid,),
        )
        return _suggestion(row) if row else None

    async def set_suggestion(self, sid: str, status: str, memory_id: str | None = None) -> None:
        await self.db.execute(
            "UPDATE memory_suggestions SET status=?, memory_id=? WHERE id=?",
            (status, memory_id, sid),
        )

    async def suggestions(
        self, status: str | None = "pending", limit: int = 200
    ) -> list[Suggestion]:
        where = "WHERE status=?" if status else ""
        params: tuple[Any, ...] = (status,) if status else ()
        rows = await self.db.fetchall(
            f"SELECT {_SCOLS} FROM memory_suggestions {where}"  # noqa: S608
            " ORDER BY created_at DESC LIMIT ?",
            (*params, limit),
        )
        return [_suggestion(r) for r in rows]

    async def pending_duplicate(self, title: str, content: str) -> bool:
        row = await self.db.fetchone(
            "SELECT 1 FROM memory_suggestions WHERE status='pending' AND lower(content)=lower(?)"
            " UNION SELECT 1 FROM memories WHERE lower(content)=lower(?) LIMIT 1",
            (content, content),
        )
        return row is not None
