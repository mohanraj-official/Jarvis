"""Persistence for projects (FR-MEM-005) and their links to conversations and locations."""

from __future__ import annotations

import sqlite3

from jarvis.contracts.memory import Project
from jarvis.core.clock import from_iso, to_iso, utc_now
from jarvis.core.ids import new_id
from jarvis.data.db import Database

_COLS = "id, name, root_path, description, created_at, last_opened_at"


def _project(row: sqlite3.Row) -> Project:
    return Project(
        id=row["id"],
        name=row["name"],
        root_path=row["root_path"],
        description=row["description"],
        created_at=from_iso(row["created_at"]),
        last_opened_at=from_iso(row["last_opened_at"]) if row["last_opened_at"] else None,
    )


class ProjectRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def add(self, name: str, root_path: str | None, description: str | None) -> Project:
        pid = new_id()
        await self.db.execute(
            f"INSERT INTO projects({_COLS}) VALUES (?,?,?,?,?,NULL)",  # noqa: S608
            (pid, name, root_path, description, to_iso(utc_now())),
        )
        p = await self.get(pid)
        assert p is not None
        return p

    async def get(self, pid: str) -> Project | None:
        row = await self.db.fetchone(f"SELECT {_COLS} FROM projects WHERE id=?", (pid,))  # noqa: S608
        return _project(row) if row else None

    async def by_name(self, name: str) -> Project | None:
        row = await self.db.fetchone(
            f"SELECT {_COLS} FROM projects WHERE lower(name)=lower(?)",  # noqa: S608
            (name,),
        )
        return _project(row) if row else None

    async def list(self) -> list[Project]:
        rows = await self.db.fetchall(
            f"SELECT {_COLS} FROM projects ORDER BY COALESCE(last_opened_at, created_at) DESC"  # noqa: S608
        )
        return [_project(r) for r in rows]

    async def update(
        self, pid: str, *, name: str, root_path: str | None, description: str | None
    ) -> Project | None:
        await self.db.execute(
            "UPDATE projects SET name=?, root_path=?, description=? WHERE id=?",
            (name, root_path, description, pid),
        )
        return await self.get(pid)

    async def delete(self, pid: str) -> bool:
        return await self.db.execute("DELETE FROM projects WHERE id=?", (pid,)) > 0

    async def touch(self, pid: str) -> None:
        await self.db.execute(
            "UPDATE projects SET last_opened_at=? WHERE id=?", (to_iso(utc_now()), pid)
        )

    async def link_conversation(self, cid: str, pid: str | None) -> None:
        await self.db.execute("UPDATE conversations SET project_id=? WHERE id=?", (pid, cid))

    async def conversations(self, pid: str) -> list[tuple[str, str]]:
        rows = await self.db.fetchall(
            "SELECT id, title FROM conversations WHERE project_id=? ORDER BY updated_at DESC",
            (pid,),
        )
        return [(r["id"], r["title"]) for r in rows]

    async def link_workspace(self, ws_id: str, pid: str | None) -> None:
        await self.db.execute("UPDATE workspaces SET project_id=? WHERE id=?", (pid, ws_id))
