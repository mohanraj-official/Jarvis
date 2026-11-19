"""Persistence for indexed folders, documents and their text chunks (FR-MEM-006)."""

from __future__ import annotations

import sqlite3
from typing import Any

from jarvis.contracts.memory import DocumentRecord, IndexedFolder
from jarvis.core.clock import from_iso, to_iso, utc_now
from jarvis.core.ids import new_id
from jarvis.data.db import Database

_FCOLS = (
    "id, path, project_id, status, checkpoint, files_total, files_done, files_indexed,"
    " files_skipped, files_failed, error, last_run_at"
)


def _folder(row: sqlite3.Row) -> IndexedFolder:
    return IndexedFolder(
        id=row["id"],
        path=row["path"],
        project_id=row["project_id"],
        status=row["status"],
        checkpoint=row["checkpoint"],
        files_total=row["files_total"],
        files_done=row["files_done"],
        files_indexed=row["files_indexed"],
        files_skipped=row["files_skipped"],
        files_failed=row["files_failed"],
        error=row["error"],
        last_run_at=from_iso(row["last_run_at"]) if row["last_run_at"] else None,
    )


class DocumentRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # -- folders ---------------------------------------------------------------------------
    async def add_folder(self, path: str, project_id: str | None = None) -> IndexedFolder:
        fid = new_id()
        await self.db.execute(
            "INSERT INTO indexed_folders(id, path, project_id, status, created_at)"
            " VALUES (?,?,?,'idle',?)",
            (fid, path, project_id, to_iso(utc_now())),
        )
        f = await self.folder(fid)
        assert f is not None
        return f

    async def folder(self, fid: str) -> IndexedFolder | None:
        row = await self.db.fetchone(
            f"SELECT {_FCOLS} FROM indexed_folders WHERE id=?",  # noqa: S608
            (fid,),
        )
        return _folder(row) if row else None

    async def folder_by_path(self, path: str) -> IndexedFolder | None:
        row = await self.db.fetchone(
            f"SELECT {_FCOLS} FROM indexed_folders WHERE lower(path)=lower(?)",  # noqa: S608
            (path,),
        )
        return _folder(row) if row else None

    async def folders(self) -> list[IndexedFolder]:
        rows = await self.db.fetchall(
            f"SELECT {_FCOLS} FROM indexed_folders ORDER BY path"  # noqa: S608
        )
        return [_folder(r) for r in rows]

    async def update_folder(self, fid: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        await self.db.execute(
            f"UPDATE indexed_folders SET {cols} WHERE id=?",  # noqa: S608
            (*fields.values(), fid),
        )

    async def delete_folder(self, fid: str) -> None:
        # documents cascade, chunks cascade, FTS rows removed by the chunk trigger
        await self.db.execute("DELETE FROM indexed_folders WHERE id=?", (fid,))

    async def interrupted(self) -> list[IndexedFolder]:
        rows = await self.db.fetchall(
            f"SELECT {_FCOLS} FROM indexed_folders WHERE status='indexing'"  # noqa: S608
        )
        return [_folder(r) for r in rows]

    # -- documents -------------------------------------------------------------------------
    async def doc_state(self, path: str) -> tuple[str, int, str, str, str] | None:
        """(id, size, mtime, sha256, status) of a known document, for change detection."""
        row = await self.db.fetchone(
            "SELECT id, size, mtime, sha256, status FROM documents WHERE path=?", (path,)
        )
        if not row:
            return None
        return (row["id"], row["size"], row["mtime"], row["sha256"], row["status"])

    async def put_document(
        self,
        *,
        path: str,
        folder_id: str | None,
        project_id: str | None,
        sha256: str,
        size: int,
        mtime: str,
        mime: str | None,
        status: str,
        error: str | None,
        chunks: list[tuple[str, int, int]],
    ) -> str:
        """Insert or replace one document and all its chunks in one transaction."""
        now = to_iso(utc_now())
        async with self.db.transaction() as tx:
            row = await tx.fetchone("SELECT id FROM documents WHERE path=?", (path,))
            if row:
                did = row["id"]
                await tx.execute("DELETE FROM document_chunks WHERE document_id=?", (did,))
                await tx.execute(
                    "UPDATE documents SET folder_id=?, project_id=?, sha256=?, size=?, mtime=?,"
                    " mime=?, status=?, error=?, indexed_at=? WHERE id=?",
                    (folder_id, project_id, sha256, size, mtime, mime, status, error, now, did),
                )
            else:
                did = new_id()
                await tx.execute(
                    "INSERT INTO documents(id, path, folder_id, project_id, sha256, size, mtime,"
                    " mime, status, error, indexed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (did, path, folder_id, project_id, sha256, size, mtime, mime, status, error,
                     now),
                )  # fmt: skip
            await tx.executemany(
                "INSERT INTO document_chunks(id, document_id, ordinal, content, start_char,"
                " end_char) VALUES (?,?,?,?,?,?)",
                [(new_id(), did, i, text, s, e) for i, (text, s, e) in enumerate(chunks)],
            )
        return did

    async def touch_document(self, did: str, mtime: str) -> None:
        """Content unchanged (same hash) but the modification time moved."""
        await self.db.execute("UPDATE documents SET mtime=? WHERE id=?", (mtime, did))

    async def remove_missing(self, folder_id: str, present: set[str]) -> int:
        rows = await self.db.fetchall(
            "SELECT id, path FROM documents WHERE folder_id=?", (folder_id,)
        )
        gone = [r["id"] for r in rows if r["path"] not in present]
        for did in gone:
            await self.db.execute("DELETE FROM documents WHERE id=?", (did,))
        return len(gone)

    async def documents(
        self, folder_id: str | None = None, limit: int = 1000
    ) -> list[DocumentRecord]:
        where, params = "", ()
        if folder_id:
            where, params = "WHERE d.folder_id=?", (folder_id,)
        rows = await self.db.fetchall(
            "SELECT d.id, d.path, d.folder_id, d.size, d.status, d.error, d.indexed_at,"  # noqa: S608
            " (SELECT COUNT(*) FROM document_chunks c WHERE c.document_id=d.id) AS n"
            f" FROM documents d {where} ORDER BY d.path LIMIT ?",
            (*params, limit),
        )
        return [
            DocumentRecord(
                id=r["id"],
                path=r["path"],
                folder_id=r["folder_id"],
                size=r["size"],
                status=r["status"],
                error=r["error"],
                chunks=r["n"],
                indexed_at=from_iso(r["indexed_at"]) if r["indexed_at"] else None,
            )
            for r in rows
        ]

    async def search(self, match: str, limit: int = 20) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT c.id, c.document_id, d.path, d.indexed_at, bm25(chunks_fts) AS rank,"
            " snippet(chunks_fts, 0, '[', ']', '…', 16) AS snip"
            " FROM chunks_fts JOIN document_chunks c ON c.rowid = chunks_fts.rowid"
            " JOIN documents d ON d.id = c.document_id"
            " WHERE chunks_fts MATCH ? ORDER BY rank LIMIT ?",
            (match, limit),
        )
        return [dict(r) for r in rows]

    async def counts(self) -> tuple[int, int]:
        row = await self.db.fetchone(
            "SELECT (SELECT COUNT(*) FROM documents) AS d,"
            " (SELECT COUNT(*) FROM document_chunks) AS c"
        )
        return (int(row["d"]), int(row["c"])) if row else (0, 0)
