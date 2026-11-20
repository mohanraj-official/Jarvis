"""Persistence for ``tasks`` and ``task_events``."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from jarvis.contracts.errors import ErrorInfo
from jarvis.contracts.tasks import ACTIVE_STATES, TaskSnapshot, TaskState
from jarvis.core.clock import from_iso, to_iso, utc_now
from jarvis.data.db import Database

_COLUMNS = (
    "id, parent_id, kind, title, status, resource_class, priority, progress, progress_message,"
    " requested_by, input_json, result_json, error_json, resumable, pausable, timeout_s, attempt,"
    " notify, created_at, started_at, finished_at"
)


def _dump(value: Any) -> str | None:
    return None if value is None else json.dumps(value, default=str)


def _iso(dt: Any) -> str | None:
    return None if dt is None else to_iso(dt)


def _row_to_snapshot(row: sqlite3.Row) -> TaskSnapshot:
    error = json.loads(row["error_json"]) if row["error_json"] else None
    return TaskSnapshot(
        id=row["id"],
        kind=row["kind"],
        title=row["title"],
        status=TaskState(row["status"]),
        resource_class=row["resource_class"],
        priority=row["priority"],
        progress=row["progress"],
        progress_message=row["progress_message"],
        requested_by=row["requested_by"],
        parent_id=row["parent_id"],
        input=json.loads(row["input_json"] or "{}"),
        result=json.loads(row["result_json"]) if row["result_json"] else None,
        error=ErrorInfo.model_validate(error) if error else None,
        resumable=bool(row["resumable"]),
        pausable=bool(row["pausable"]),
        timeout_s=row["timeout_s"],
        attempt=row["attempt"],
        notify=row["notify"],
        created_at=from_iso(row["created_at"]),
        started_at=from_iso(row["started_at"]) if row["started_at"] else None,
        finished_at=from_iso(row["finished_at"]) if row["finished_at"] else None,
    )


class TaskRepository:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.last_interrupted: dict[str, str] = {}  # id → status before the restart

    async def insert(self, snap: TaskSnapshot) -> None:
        await self.db.execute(
            f"INSERT INTO tasks ({_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",  # noqa: S608
            (
                snap.id,
                snap.parent_id,
                snap.kind,
                snap.title,
                snap.status.value,
                snap.resource_class,
                snap.priority,
                snap.progress,
                snap.progress_message,
                snap.requested_by,
                json.dumps(snap.input, default=str),
                _dump(snap.result),
                _dump(snap.error.model_dump(mode="json") if snap.error else None),
                int(snap.resumable),
                int(snap.pausable),
                snap.timeout_s,
                snap.attempt,
                snap.notify,
                to_iso(snap.created_at),
                _iso(snap.started_at),
                _iso(snap.finished_at),
            ),
        )

    async def update(self, snap: TaskSnapshot) -> None:
        await self.db.execute(
            "UPDATE tasks SET status=?, progress=?, progress_message=?, result_json=?,"
            " error_json=?, attempt=?, started_at=?, finished_at=? WHERE id=?",
            (
                snap.status.value,
                snap.progress,
                snap.progress_message,
                _dump(snap.result),
                _dump(snap.error.model_dump(mode="json") if snap.error else None),
                snap.attempt,
                _iso(snap.started_at),
                _iso(snap.finished_at),
                snap.id,
            ),
        )

    async def set_checkpoint(self, task_id: str, state: dict[str, Any]) -> None:
        await self.db.execute(
            "UPDATE tasks SET checkpoint_json=? WHERE id=?",
            (json.dumps(state, default=str), task_id),
        )

    async def get_checkpoint(self, task_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT checkpoint_json FROM tasks WHERE id=?", (task_id,))
        return json.loads(row[0]) if row and row[0] else None

    async def add_event(self, task_id: str, type_: str, data: dict[str, Any] | None = None) -> None:
        await self.db.execute(
            "INSERT INTO task_events(task_id, ts, type, data_json) VALUES (?,?,?,?)",
            (task_id, to_iso(utc_now()), type_, json.dumps(data or {}, default=str)),
        )

    async def events(self, task_id: str) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT ts, type, data_json FROM task_events WHERE task_id=? ORDER BY id", (task_id,)
        )
        return [
            {"ts": r["ts"], "type": r["type"], "data": json.loads(r["data_json"])} for r in rows
        ]

    async def get(self, task_id: str) -> TaskSnapshot | None:
        row = await self.db.fetchone(f"SELECT {_COLUMNS} FROM tasks WHERE id=?", (task_id,))  # noqa: S608
        return _row_to_snapshot(row) if row else None

    async def list(
        self, statuses: set[TaskState] | None = None, limit: int = 100
    ) -> list[TaskSnapshot]:
        if statuses:
            marks = ",".join("?" * len(statuses))
            rows = await self.db.fetchall(
                f"SELECT {_COLUMNS} FROM tasks WHERE status IN ({marks})"  # noqa: S608
                " ORDER BY created_at DESC LIMIT ?",
                (*[s.value for s in statuses], limit),
            )
        else:
            rows = await self.db.fetchall(
                f"SELECT {_COLUMNS} FROM tasks ORDER BY created_at DESC LIMIT ?",  # noqa: S608
                (limit,),
            )
        return [_row_to_snapshot(r) for r in rows]

    async def children(self, parent_id: str) -> list[TaskSnapshot]:
        rows = await self.db.fetchall(
            f"SELECT {_COLUMNS} FROM tasks WHERE parent_id=? ORDER BY created_at",  # noqa: S608
            (parent_id,),
        )
        return [_row_to_snapshot(r) for r in rows]

    async def recent(self, kinds: set[str], limit: int = 50) -> list[TaskSnapshot]:
        marks = ",".join("?" * len(kinds))
        rows = await self.db.fetchall(
            f"SELECT {_COLUMNS} FROM tasks WHERE kind IN ({marks})"  # noqa: S608
            " ORDER BY created_at DESC LIMIT ?",
            (*sorted(kinds), limit),
        )
        return [_row_to_snapshot(r) for r in rows]

    async def query(self, statuses: set[TaskState] | None = None, *, kind_like: str | None = None,
                    text: str | None = None, top_level: bool = False, limit: int = 200) -> list[TaskSnapshot]:  # fmt: skip
        """Tasks for the Tasks page (newest first): by state, kind prefix and title text."""
        where, args = [], []
        if statuses:
            where.append(f"status IN ({','.join('?' * len(statuses))})")
            args += [s.value for s in statuses]
        if kind_like:
            where.append("kind LIKE ?")
            args.append(kind_like.replace("%", "") + "%")
        if text:
            where.append("title LIKE ?")
            args.append("%" + text.replace("%", "") + "%")
        if top_level:
            where.append("parent_id IS NULL")
        sql = f"SELECT {_COLUMNS} FROM tasks"  # noqa: S608
        if where:
            sql += " WHERE " + " AND ".join(where)
        rows = await self.db.fetchall(sql + " ORDER BY created_at DESC LIMIT ?", (*args, limit))
        return [_row_to_snapshot(r) for r in rows]

    async def purge_finished(self, before_iso: str, terminal: set[TaskState]) -> int:
        """Delete finished top-level tasks (and, by cascade, their children and events) that
        ended before ``before_iso``. Returns how many top-level tasks were removed."""
        marks = ",".join("?" * len(terminal))
        async with self.db.transaction() as tx:
            rows = await tx.fetchall(
                f"SELECT id FROM tasks WHERE parent_id IS NULL AND status IN ({marks})"  # noqa: S608
                " AND finished_at IS NOT NULL AND finished_at < ?",
                (*[s.value for s in terminal], before_iso),
            )
            ids = [r["id"] for r in rows]
            for i in range(0, len(ids), 200):
                chunk = ids[i : i + 200]
                q = ",".join("?" * len(chunk))
                sub = f"SELECT id FROM tasks WHERE parent_id IN ({q})"  # noqa: S608
                await tx.execute(f"DELETE FROM task_events WHERE task_id IN ({sub})", chunk)  # noqa: S608
                await tx.execute(f"DELETE FROM task_events WHERE task_id IN ({q})", chunk)  # noqa: S608
                await tx.execute(f"DELETE FROM tasks WHERE parent_id IN ({q})", chunk)  # noqa: S608
                await tx.execute(f"DELETE FROM tasks WHERE id IN ({q})", chunk)  # noqa: S608
        return len(ids)

    async def mark_interrupted(self) -> list[str]:
        """Mark every non-terminal task as interrupted (called once at startup)."""
        active = [s.value for s in ACTIVE_STATES]
        marks = ",".join("?" * len(active))
        now = to_iso(utc_now())
        async with self.db.transaction() as tx:
            rows = await tx.fetchall(
                f"SELECT id, status FROM tasks WHERE status IN ({marks})",  # noqa: S608
                active,
            )
            ids = [r["id"] for r in rows]
            self.last_interrupted = {r["id"]: r["status"] for r in rows}
            for r in rows:
                await tx.execute(
                    "UPDATE tasks SET status='interrupted', finished_at=? WHERE id=?",
                    (now, r["id"]),
                )
                await tx.execute(
                    "INSERT INTO task_events(task_id, ts, type, data_json) VALUES (?,?,?,?)",
                    (
                        r["id"],
                        now,
                        "interrupted",
                        json.dumps({"previous_status": r["status"], "reason": "application exit"}),
                    ),
                )
        return ids
