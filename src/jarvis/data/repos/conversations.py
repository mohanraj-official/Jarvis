"""Persistence for conversations and messages (incl. FTS5 search)."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from jarvis.contracts.chat import Conversation, ConversationSummary, MessageRecord
from jarvis.core.clock import from_iso, to_iso, utc_now
from jarvis.core.ids import new_id
from jarvis.data.db import Database

_CONV_COLS = (
    "id, title, title_auto, created_at, updated_at, archived, profile, summary, summary_upto"
)
_MSG_COLS = (
    "id, conversation_id, role, content, status, model, prompt_tokens, completion_tokens,"
    " metadata_json, created_at"
)


def fts_query(text: str) -> str | None:
    """Turn free text into a safe FTS5 query: each word quoted, prefix-matched, ANDed.
    Prevents FTS syntax (quotes, operators, column filters) from user input."""
    words = re.findall(r"\w+", text, flags=re.UNICODE)
    if not words:
        return None
    return " ".join(f'"{w}"*' for w in words[:12])


def _conv(row: sqlite3.Row) -> Conversation:
    return Conversation(
        id=row["id"],
        title=row["title"],
        title_auto=bool(row["title_auto"]),
        created_at=from_iso(row["created_at"]),
        updated_at=from_iso(row["updated_at"]),
        archived=bool(row["archived"]),
        profile=row["profile"],
        summary=row["summary"],
        summary_upto=row["summary_upto"],
    )


def _msg(row: sqlite3.Row) -> MessageRecord:
    return MessageRecord(
        id=row["id"],
        conversation_id=row["conversation_id"],
        role=row["role"],
        content=row["content"],
        status=row["status"],
        model=row["model"],
        prompt_tokens=row["prompt_tokens"],
        completion_tokens=row["completion_tokens"],
        metadata=json.loads(row["metadata_json"] or "{}"),
        created_at=from_iso(row["created_at"]),
    )


class ConversationRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # -- conversations ---------------------------------------------------------------------
    async def create(self, title: str | None, profile: str) -> Conversation:
        now = to_iso(utc_now())
        cid = new_id()
        await self.db.execute(
            "INSERT INTO conversations(id, title, title_auto, created_at, updated_at, profile)"
            " VALUES (?,?,?,?,?,?)",
            (cid, title or "New conversation", 0 if title else 1, now, now, profile),
        )
        conv = await self.get(cid)
        assert conv is not None
        return conv

    async def get(self, cid: str) -> Conversation | None:
        row = await self.db.fetchone(f"SELECT {_CONV_COLS} FROM conversations WHERE id=?", (cid,))  # noqa: S608
        return _conv(row) if row else None

    async def update(self, cid: str, **fields: Any) -> None:
        allowed = {"title", "title_auto", "archived", "profile", "summary", "summary_upto"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        cols = ", ".join(f"{k}=?" for k in sets)
        await self.db.execute(
            f"UPDATE conversations SET {cols}, updated_at=? WHERE id=?",  # noqa: S608 (keys whitelisted)
            (
                *[int(v) if isinstance(v, bool) else v for v in sets.values()],
                to_iso(utc_now()),
                cid,
            ),
        )

    async def touch(self, cid: str) -> None:
        await self.db.execute(
            "UPDATE conversations SET updated_at=? WHERE id=?", (to_iso(utc_now()), cid)
        )

    async def delete(self, cid: str) -> None:
        await self.db.execute("DELETE FROM conversations WHERE id=?", (cid,))

    async def list(
        self, *, include_archived: bool = False, limit: int = 100
    ) -> list[ConversationSummary]:
        where = "" if include_archived else " WHERE archived=0"
        rows = await self.db.fetchall(
            "SELECT id, title, updated_at, archived FROM conversations"  # noqa: S608 (constant)
            + where
            + " ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        )
        return [
            ConversationSummary(
                id=r["id"],
                title=r["title"],
                updated_at=from_iso(r["updated_at"]),
                archived=bool(r["archived"]),
            )
            for r in rows
        ]

    async def search(self, text: str, limit: int = 50) -> list[ConversationSummary]:
        """Title substring OR full-text match in non-superseded messages."""
        out: dict[str, ConversationSummary] = {}
        like = f"%{text.strip()}%"
        for r in await self.db.fetchall(
            "SELECT id, title, updated_at, archived FROM conversations WHERE title LIKE ?"
            " ORDER BY updated_at DESC LIMIT ?",
            (like, limit),
        ):
            out[r["id"]] = ConversationSummary(
                id=r["id"],
                title=r["title"],
                updated_at=from_iso(r["updated_at"]),
                archived=bool(r["archived"]),
            )
        q = fts_query(text)
        if q:
            rows = await self.db.fetchall(
                "SELECT c.id, c.title, c.updated_at, c.archived,"
                " snippet(messages_fts, 0, '[', ']', '…', 12) AS snip"
                " FROM messages_fts JOIN messages m ON m.rowid = messages_fts.rowid"
                " JOIN conversations c ON c.id = m.conversation_id"
                " WHERE messages_fts MATCH ? AND m.superseded = 0"
                " ORDER BY c.updated_at DESC LIMIT ?",
                (q, limit),
            )
            for r in rows:
                if r["id"] not in out:
                    out[r["id"]] = ConversationSummary(
                        id=r["id"], title=r["title"], updated_at=from_iso(r["updated_at"]),
                        archived=bool(r["archived"]), snippet=r["snip"] or "",
                    )  # fmt: skip
        return sorted(out.values(), key=lambda c: c.updated_at, reverse=True)[:limit]

    # -- messages ------------------------------------------------------------------------
    async def add_message(
        self,
        cid: str,
        role: str,
        content: str,
        *,
        status: str = "complete",
        metadata: dict[str, Any] | None = None,
        model: str | None = None,
    ) -> MessageRecord:
        mid = new_id()
        await self.db.execute(
            "INSERT INTO messages(id, conversation_id, role, content, status, model,"
            " metadata_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (mid, cid, role, content, status, model, json.dumps(metadata or {}), to_iso(utc_now())),
        )
        await self.touch(cid)
        row = await self.db.fetchone(f"SELECT {_MSG_COLS} FROM messages WHERE id=?", (mid,))  # noqa: S608
        return _msg(row)

    async def finish_message(
        self,
        mid: str,
        *,
        content: str,
        status: str,
        model: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if metadata is None:
            await self.db.execute(
                "UPDATE messages SET content=?, status=?, model=COALESCE(?, model),"
                " prompt_tokens=?, completion_tokens=? WHERE id=?",
                (content, status, model, prompt_tokens, completion_tokens, mid),
            )
        else:
            await self.db.execute(
                "UPDATE messages SET content=?, status=?, model=COALESCE(?, model),"
                " prompt_tokens=?, completion_tokens=?, metadata_json=? WHERE id=?",
                (
                    content,
                    status,
                    model,
                    prompt_tokens,
                    completion_tokens,
                    json.dumps(metadata),
                    mid,
                ),
            )

    async def set_metadata(self, mid: str, metadata: dict[str, Any]) -> None:
        await self.db.execute(
            "UPDATE messages SET metadata_json=? WHERE id=?", (json.dumps(metadata), mid)
        )

    async def get_message(self, mid: str) -> MessageRecord | None:
        row = await self.db.fetchone(f"SELECT {_MSG_COLS} FROM messages WHERE id=?", (mid,))  # noqa: S608
        return _msg(row) if row else None

    async def messages(self, cid: str, *, include_superseded: bool = False) -> list[MessageRecord]:
        rows = await self.db.fetchall(
            f"SELECT {_MSG_COLS} FROM messages WHERE conversation_id=?"  # noqa: S608
            + ("" if include_superseded else " AND superseded=0")
            + " ORDER BY created_at, rowid",
            (cid,),
        )
        return [_msg(r) for r in rows]

    async def supersede(self, mids: list[str]) -> None:
        for mid in mids:
            await self.db.execute("UPDATE messages SET superseded=1 WHERE id=?", (mid,))

    async def mark_interrupted_streams(self) -> int:
        """Assistant messages left 'streaming' by a crash become 'cancelled' at startup."""
        return await self.db.execute(
            "UPDATE messages SET status='cancelled' WHERE status='streaming'"
        )
