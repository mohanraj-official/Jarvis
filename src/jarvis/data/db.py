"""Async SQLite access (ADR-008, docs/10 §1).

One aiosqlite connection (its own thread) per process, in autocommit mode. All statements
are serialised by an ``asyncio.Lock``; :meth:`Database.transaction` holds the lock for the
whole ``BEGIN IMMEDIATE … COMMIT`` block so concurrent coroutines cannot interleave.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiosqlite

from jarvis.contracts.errors import ErrorCode, JarvisError

log = logging.getLogger(__name__)

Params = Sequence[Any] | dict[str, Any]

PRAGMAS = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=NORMAL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA busy_timeout=5000",
)


class Tx:
    """Statement interface inside a transaction (lock already held)."""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

    async def execute(self, sql: str, params: Params = ()) -> int:
        cur = await self._conn.execute(sql, params)
        try:
            return cur.rowcount
        finally:
            await cur.close()

    async def executemany(self, sql: str, rows: Iterable[Params]) -> None:
        await self._conn.executemany(sql, rows)

    async def fetchone(self, sql: str, params: Params = ()) -> sqlite3.Row | None:
        async with self._conn.execute(sql, params) as cur:
            return await cur.fetchone()

    async def fetchall(self, sql: str, params: Params = ()) -> list[sqlite3.Row]:
        async with self._conn.execute(sql, params) as cur:
            return list(await cur.fetchall())


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    @property
    def is_open(self) -> bool:
        return self._conn is not None

    async def open(self) -> None:
        if self._conn is not None:
            return
        try:
            pending = aiosqlite.connect(self.path, isolation_level=None)
            # aiosqlite's worker thread is non-daemon: if the connection were ever left open
            # (e.g. a shutdown cut short), the process could not exit. The thread is created
            # in Connection.__init__ and started on await, so mark it daemon before starting.
            worker = getattr(pending, "_thread", None)
            if worker is not None and not worker.is_alive():
                worker.daemon = True
            conn = await pending
        except sqlite3.Error as exc:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, f"Cannot open database: {exc}") from exc
        conn.row_factory = sqlite3.Row
        for pragma in PRAGMAS:
            await conn.execute(pragma)
        self._conn = conn
        log.info("database opened", extra={"path": str(self.path)})

    async def close(self) -> None:
        if self._conn is None:
            return
        async with self._lock:
            conn, self._conn = self._conn, None
            await conn.close()
        log.info("database closed")

    def _require(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "Database is not open")
        return self._conn

    async def execute(self, sql: str, params: Params = ()) -> int:
        async with self._lock:
            return await Tx(self._require()).execute(sql, params)

    async def fetchone(self, sql: str, params: Params = ()) -> sqlite3.Row | None:
        async with self._lock:
            return await Tx(self._require()).fetchone(sql, params)

    async def fetchall(self, sql: str, params: Params = ()) -> list[sqlite3.Row]:
        async with self._lock:
            return await Tx(self._require()).fetchall(sql, params)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Tx]:
        async with self._lock:
            conn = self._require()
            await conn.execute("BEGIN IMMEDIATE")
            try:
                yield Tx(conn)
            except BaseException:
                await conn.execute("ROLLBACK")
                raise
            else:
                await conn.execute("COMMIT")
