"""Append-only, hash-chained audit log (FR-SEC-006, NFR-SEC-007, docs/10 §3).

Every row stores ``prev_hash`` and ``hash = sha256(prev_hash + canonical_json(row))`` where the
canonical JSON has sorted keys and no whitespace. Database triggers reject UPDATE and DELETE.
``verify()`` recomputes the chain and returns the first sequence number that does not match, so
an edit made outside JARVIS (for example with a SQLite editor after dropping the triggers) is
detected.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from jarvis.core.clock import to_iso, utc_now
from jarvis.core.redact import redact
from jarvis.data.db import Database

GENESIS = "0" * 64


def canonical(row: dict[str, Any]) -> str:
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def entry_hash(prev_hash: str, row: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + canonical(row)).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    entries: int
    first_bad_seq: int | None = None
    reason: str = ""


class AuditLog:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def append(
        self,
        *,
        actor: str,
        action: str,
        outcome: str,
        target: str | None = None,
        level: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> int:
        """Append one entry; returns its sequence number. Details are redacted first."""
        details_json = canonical(redact(details or {}))
        async with self.db.transaction() as tx:
            last = await tx.fetchone("SELECT seq, hash FROM audit_log ORDER BY seq DESC LIMIT 1")
            prev = last["hash"] if last else GENESIS
            seq = (last["seq"] if last else 0) + 1
            row = {
                "seq": seq,
                "ts": to_iso(utc_now()),
                "actor": actor,
                "action": action,
                "target": target,
                "level": level,
                "outcome": outcome,
                "details_json": details_json,
                "prev_hash": prev,
            }
            await tx.execute(
                "INSERT INTO audit_log(seq, ts, actor, action, target, level, outcome,"
                " details_json,"
                " prev_hash, hash) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    seq,
                    row["ts"],
                    actor,
                    action,
                    target,
                    level,
                    outcome,
                    details_json,
                    prev,
                    entry_hash(prev, row),
                ),
            )
        return seq

    async def recent(self, limit: int = 200, *, target: str | None = None) -> list[dict[str, Any]]:
        if target:
            rows = await self.db.fetchall(
                "SELECT * FROM audit_log WHERE target=? OR details_json LIKE ?"
                " ORDER BY seq DESC LIMIT ?",
                (target, f'%"{target}"%', limit),
            )
        else:
            rows = await self.db.fetchall(
                "SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?", (limit,)
            )
        return [dict(r) for r in rows]

    async def last(self, action: str) -> dict[str, Any] | None:
        row = await self.db.fetchone(
            "SELECT * FROM audit_log WHERE action=? ORDER BY seq DESC LIMIT 1", (action,)
        )
        return dict(row) if row else None

    async def verify(self) -> VerifyResult:
        rows = await self.db.fetchall("SELECT * FROM audit_log ORDER BY seq")
        prev = GENESIS
        expected_seq = 1
        for r in rows:
            row = {k: r[k] for k in r.keys() if k != "hash"}  # noqa: SIM118 (sqlite3.Row)
            if r["seq"] != expected_seq:
                return VerifyResult(False, len(rows), r["seq"], f"entry {expected_seq} is missing")
            if r["prev_hash"] != prev:
                return VerifyResult(
                    False, len(rows), r["seq"], "link to the previous entry is broken"
                )
            if entry_hash(prev, row) != r["hash"]:
                return VerifyResult(
                    False, len(rows), r["seq"], "entry was changed after it was written"
                )
            prev = r["hash"]
            expected_seq += 1
        return VerifyResult(True, len(rows))
