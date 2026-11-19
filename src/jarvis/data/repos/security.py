"""Persistence for tool calls, approvals, persistent grants and authorised locations
(migration 0004_security, docs/10 §3). The audit log has its own module (security/audit.py)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime
from typing import Any

from jarvis.contracts.approvals import ApprovalRequest
from jarvis.contracts.policy import Grant, Workspace
from jarvis.core.clock import from_iso, to_iso, utc_now
from jarvis.core.ids import new_id
from jarvis.data.db import Database


def _dt(v: str | None) -> datetime | None:
    return from_iso(v) if v else None


class ToolCallRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def start(
        self,
        *,
        call_id: str,
        tool: str,
        agent_id: str,
        args: dict[str, Any],
        level: int,
        risks: list[str],
        origin: str,
        task_id: str | None,
        conversation_id: str | None,
    ) -> None:
        # Task rows are written by TaskManager's background queue; one may not be there yet.
        # A tool call must always be recorded, so retry briefly, then record it unlinked.
        for attempt in range(3):
            linked_task = task_id if attempt < 2 else None
            try:
                await self._insert(call_id, tool, agent_id, args, level, risks, origin,
                                   linked_task, conversation_id)  # fmt: skip
                return
            except sqlite3.IntegrityError:
                if attempt == 0:
                    await asyncio.sleep(0.1)
        raise RuntimeError("tool call could not be recorded")

    async def _insert(
        self, call_id: str, tool: str, agent_id: str, args: dict[str, Any], level: int,
        risks: list[str], origin: str, task_id: str | None, conversation_id: str | None,
    ) -> None:  # fmt: skip
        await self.db.execute(
            "INSERT INTO tool_calls(id, task_id, conversation_id, agent_id, tool, args_json, level,"
            " risk, origin, status, started_at) VALUES (?,?,?,?,?,?,?,?,?, 'running', ?)",
            (
                call_id,
                task_id,
                conversation_id,
                agent_id,
                tool,
                json.dumps(args, ensure_ascii=False, default=str),
                level,
                ",".join(risks),
                origin,
                to_iso(utc_now()),
            ),
        )

    async def finish(
        self,
        call_id: str,
        *,
        status: str,
        decision: str | None,
        error_code: str | None,
        result_summary: str | None,
        duration_ms: int,
    ) -> None:
        await self.db.execute(
            "UPDATE tool_calls SET status=?, decision=?, error_code=?, result_summary=?,"
            " finished_at=?, duration_ms=? WHERE id=?",
            (status, decision, error_code, result_summary, to_iso(utc_now()), duration_ms, call_id),
        )

    async def set_decision(self, call_id: str, decision: str) -> None:
        await self.db.execute("UPDATE tool_calls SET decision=? WHERE id=?", (decision, call_id))

    async def mark_interrupted(self) -> int:
        """Calls left 'running' by a crash or forced exit."""
        return await self.db.execute(
            "UPDATE tool_calls SET status='cancelled', error_code='E_CANCELLED', finished_at=?"
            " WHERE status='running'",
            (to_iso(utc_now()),),
        )

    async def recent(
        self,
        *,
        limit: int = 500,
        query: str | None = None,
        status: str | None = None,
        level: int | None = None,
    ) -> list[dict[str, Any]]:
        where, params = [], []
        if query:
            where.append("(tool LIKE ? OR args_json LIKE ? OR result_summary LIKE ?)")
            like = f"%{query}%"
            params += [like, like, like]
        if status:
            where.append("status=?")
            params.append(status)
        if level:
            where.append("level=?")
            params.append(level)
        sql = "SELECT * FROM tool_calls"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY started_at DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in await self.db.fetchall(sql, tuple(params))]

    async def get(self, call_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT * FROM tool_calls WHERE id=?", (call_id,))
        return dict(row) if row else None


class ApprovalRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def add(self, req: ApprovalRequest) -> None:
        await self.db.execute(
            "INSERT INTO approvals(id, tool_call_id, preview_json, requested_at) VALUES (?,?,?,?)",
            (req.id, req.call_id, req.model_dump_json(), to_iso(req.requested_at)),
        )

    async def decide(self, approval_id: str, decision: str, decided_at: datetime) -> None:
        await self.db.execute(
            "UPDATE approvals SET decision=?, decided_at=? WHERE id=?",
            (decision, to_iso(decided_at), approval_id),
        )

    async def expire_open(self) -> int:
        """Approvals still open from a previous run can never be answered: mark them timed out."""
        return await self.db.execute(
            "UPDATE approvals SET decision='timeout', decided_at=? WHERE decision IS NULL",
            (to_iso(utc_now()),),
        )


class GrantRepository:
    """Persistent ("Always allow") grants. Session grants never reach the database."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row(r: sqlite3.Row) -> Grant:
        return Grant(
            id=r["id"],
            tool_pattern=r["tool_pattern"],
            effect=r["effect"],
            scope=json.loads(r["scope_json"]),
            persistent=True,
            created_at=from_iso(r["created_at"]),
            expires_at=_dt(r["expires_at"]),
            note=r["note"],
        )

    async def all(self) -> list[Grant]:
        return [
            self._row(r)
            for r in await self.db.fetchall("SELECT * FROM permission_grants ORDER BY created_at")
        ]

    async def add(self, g: Grant) -> None:
        await self.db.execute(
            "INSERT INTO permission_grants(id, tool_pattern, scope_json, effect, created_at,"
            " expires_at, note) VALUES (?,?,?,?,?,?,?)",
            (
                g.id,
                g.tool_pattern,
                json.dumps(g.scope),
                g.effect,
                to_iso(g.created_at),
                to_iso(g.expires_at) if g.expires_at else None,
                g.note,
            ),
        )

    async def remove(self, grant_id: str) -> bool:
        return await self.db.execute("DELETE FROM permission_grants WHERE id=?", (grant_id,)) > 0


class WorkspaceRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row(r: sqlite3.Row) -> Workspace:
        return Workspace(
            id=r["id"],
            path=r["path"],
            label=r["label"],
            access=r["access"],
            kind=r["kind"],
            created_at=from_iso(r["created_at"]),
        )

    async def all(self) -> list[Workspace]:
        return [
            self._row(r) for r in await self.db.fetchall("SELECT * FROM workspaces ORDER BY label")
        ]

    async def add(self, path: str, label: str, access: str, kind: str = "folder") -> Workspace:
        ws = Workspace(id=new_id(), path=path, label=label, access=access, kind=kind,  # type: ignore[arg-type]
                       created_at=utc_now())  # fmt: skip
        await self.db.execute(
            "INSERT INTO workspaces(id, path, label, access, kind, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (ws.id, ws.path, ws.label, ws.access, ws.kind, to_iso(ws.created_at)),
        )
        return ws

    async def set_access(self, ws_id: str, access: str) -> bool:
        return (
            await self.db.execute("UPDATE workspaces SET access=? WHERE id=?", (access, ws_id)) > 0
        )

    async def set_kind(self, ws_id: str, kind: str, label: str | None = None) -> bool:
        if label:
            return (
                await self.db.execute(
                    "UPDATE workspaces SET kind=?, label=? WHERE id=?", (kind, label, ws_id)
                )
                > 0
            )
        return await self.db.execute("UPDATE workspaces SET kind=? WHERE id=?", (kind, ws_id)) > 0

    async def remove(self, ws_id: str) -> bool:
        return await self.db.execute("DELETE FROM workspaces WHERE id=?", (ws_id,)) > 0
