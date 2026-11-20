"""Document indexing (FR-MEM-006, prompt 08 §8.5): a background task per folder.

- Only folders inside an authorised location (PathGuard) can be indexed; sensitive files
  (``.env``, keys, …) and protected locations are skipped, never read.
- Files are visited in a stable sorted order. After each batch the last finished path is
  stored as the folder's checkpoint, so an interrupted run (pause, app closed, crash) resumes
  where it stopped. Unchanged files (same size and modification time, or same SHA-256) are not
  re-extracted.
- Extraction runs in worker threads; the task is pausable (Tasks page) and cancellable.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.memory import IndexedFolder
from jarvis.contracts.tasks import TaskSpec
from jarvis.core.clock import to_iso, utc_now
from jarvis.core.events import EventBus
from jarvis.data.repos.documents import DocumentRepository
from jarvis.memory.extractors import (
    INDEXABLE,
    SKIP_DIRS,
    ExtractFailed,
    Skip,
    chunk,
    extract,
)
from jarvis.security.paths_guard import PathGuard
from jarvis.tasks.context import TaskContext
from jarvis.tasks.manager import TaskManager

log = logging.getLogger(__name__)

BATCH = 25  # files between checkpoint/progress writes
MAX_FILES = 50_000


def _key(path: str) -> str:
    return os.path.normcase(path)


def walk(root: Path, guard: PathGuard | None) -> Iterator[Path]:
    """Indexable files under ``root`` in sorted order; skips build/VCS folders, sensitive
    files and anything that is not a regular file (links are not followed)."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")
        )
        base = Path(dirpath)
        if guard is not None and guard.is_sensitive(base):
            dirnames[:] = []
            continue
        for name in sorted(filenames):
            p = base / name
            if p.suffix.lower() not in INDEXABLE:
                continue
            if guard is not None and guard.is_sensitive(p):
                continue
            if p.is_symlink():
                continue
            yield p


class DocumentIndexer:
    def __init__(
        self, repo: DocumentRepository, tasks: TaskManager, bus: EventBus, guard: PathGuard | None
    ) -> None:
        self.repo = repo
        self.tasks = tasks
        self.bus = bus
        self.guard = guard
        self._running: dict[str, str] = {}  # folder id -> task id

    def running_task(self, folder_id: str) -> str | None:
        return self._running.get(folder_id)

    async def start(self) -> None:
        """Folders left 'indexing' by a previous run were interrupted: mark them paused so the
        user can resume from the checkpoint."""
        for f in await self.repo.interrupted():
            await self.repo.update_folder(f.id, status="paused")

    async def add_folder(self, raw: str, project_id: str | None = None) -> IndexedFolder:
        path = self._check(raw)
        existing = await self.repo.folder_by_path(str(path))
        if existing:
            return existing
        return await self.repo.add_folder(str(path), project_id)

    def _check(self, raw: str) -> Path:
        if self.guard is None:
            return Path(raw).resolve()
        check = self.guard.check(raw, "read")
        if check.verdict != "inside" or check.path is None:
            raise JarvisError.of(
                ErrorCode.PERMISSION_DENIED,
                f"{raw} is not inside a location JARVIS may read ({check.reason}).",
                hint="Add the folder on the Permissions page first.",
            )
        if not check.path.is_dir():
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"{check.path} is not a folder.")
        return check.path

    async def index_folder(self, folder_id: str, *, restart: bool = False) -> str:
        """Start (or resume) indexing; returns the task id."""
        folder = await self.repo.folder(folder_id)
        if folder is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "That folder is not in the index list.")
        if folder_id in self._running:
            return self._running[folder_id]
        self._check(folder.path)  # the location may have been removed since
        if restart:
            await self.repo.update_folder(folder_id, checkpoint=None)
        spec = TaskSpec(
            kind="memory.index",
            title=f"Index documents in {Path(folder.path).name or folder.path}"[:200],
            resource_class="io",
            priority=20,
            pausable=True,
            resumable=True,
            notify="on_failure",
            input={"folder_id": folder_id, "path": folder.path},
        )
        handle = await self.tasks.submit(spec, self._run(folder_id))
        self._running[folder_id] = handle.id
        return handle.id

    async def resumer(self, snap, checkpoint) -> Any:
        """Rebuild an interrupted indexing task (Phase 15): the folder's own checkpoint says
        where to continue. The location is checked again: access may have been removed."""
        folder_id = (snap.input or {}).get("folder_id")
        folder = await self.repo.folder(folder_id) if folder_id else None
        if folder is None or folder_id in self._running:
            return None
        self._check(folder.path)
        self._running[folder_id] = snap.id
        return self._run(folder_id)

    async def pause(self, folder_id: str) -> None:
        """Stop now; the checkpoint lets the next run continue from here."""
        tid = self._running.get(folder_id)
        if tid:
            await self.tasks.cancel(tid)
        await self.repo.update_folder(folder_id, status="paused")
        self._publish(folder_id)

    async def remove_folder(self, folder_id: str) -> None:
        tid = self._running.get(folder_id)
        if tid:
            await self.tasks.cancel(tid)
        await self.repo.delete_folder(folder_id)
        self._publish(folder_id)

    def _publish(self, folder_id: str) -> None:
        self.bus.publish("memory.index", {"folder_id": folder_id})

    def _run(self, folder_id: str):
        async def run(ctx: TaskContext) -> dict[str, Any]:
            folder = await self.repo.folder(folder_id)
            assert folder is not None
            root = Path(folder.path)
            stats = {"indexed": 0, "unchanged": 0, "skipped": 0, "failed": 0, "removed": 0}
            try:
                await self.repo.update_folder(
                    folder_id, status="indexing", error=None, last_run_at=to_iso(utc_now())
                )
                self._publish(folder_id)
                ctx.progress(None, "Listing files")
                files = await asyncio.to_thread(lambda: list(walk(root, self.guard)))
                if len(files) > MAX_FILES:
                    raise JarvisError.of(
                        ErrorCode.RESOURCE_LIMIT,
                        f"{len(files):,} files; at most {MAX_FILES:,} per folder.",
                        hint="Index smaller sub-folders.",
                    )
                present = {str(p) for p in files}
                checkpoint = folder.checkpoint
                resume_from = _key(checkpoint) if checkpoint else None
                todo = [p for p in files if resume_from is None or _key(str(p)) > resume_from]
                done_before = len(files) - len(todo)
                counts = {
                    "files_indexed": folder.files_indexed if checkpoint else 0,
                    "files_skipped": folder.files_skipped if checkpoint else 0,
                    "files_failed": folder.files_failed if checkpoint else 0,
                }
                await self.repo.update_folder(
                    folder_id, files_total=len(files), files_done=done_before, **counts
                )
                for i, path in enumerate(todo, start=1):
                    await ctx.wait_if_paused()
                    outcome = await self._index_one(path, folder)
                    stats[outcome] += 1
                    if outcome in ("indexed", "unchanged"):
                        counts["files_indexed"] += 1
                    elif outcome == "skipped":
                        counts["files_skipped"] += 1
                    else:
                        counts["files_failed"] += 1
                    done = done_before + i
                    ctx.progress(done / max(1, len(files)), f"{done:,} of {len(files):,} files")
                    if i % BATCH == 0 or i == len(todo):
                        await self.repo.update_folder(
                            folder_id, checkpoint=str(path), files_done=done, **counts
                        )
                        self._publish(folder_id)
                stats["removed"] = await self.repo.remove_missing(folder_id, present)
                await self.repo.update_folder(
                    folder_id, status="done", checkpoint=None, files_done=len(files), **counts
                )
                return {"files": len(files), **stats}
            except asyncio.CancelledError:
                await asyncio.shield(self.repo.update_folder(folder_id, status="paused"))
                raise
            except JarvisError as exc:
                await self.repo.update_folder(folder_id, status="failed", error=exc.info.message)
                raise
            except Exception as exc:
                log.exception("indexing failed")
                await self.repo.update_folder(
                    folder_id, status="failed", error=f"{type(exc).__name__}: {exc}"[:300]
                )
                raise
            finally:
                self._running.pop(folder_id, None)
                self._publish(folder_id)

        return run

    async def _index_one(self, path: Path, folder: IndexedFolder) -> str:
        try:
            st = await asyncio.to_thread(path.stat)
        except OSError as exc:
            await self._record(path, folder, "", 0, "", "failed", str(exc.strerror or exc), [])
            return "failed"
        mtime = datetime.fromtimestamp(st.st_mtime, UTC).isoformat()
        known = await self.repo.doc_state(str(path))
        if known and known[1] == st.st_size and known[2] == mtime:
            return {"indexed": "unchanged", "skipped": "skipped"}.get(known[4], "failed")
        try:
            ex = await asyncio.to_thread(extract, path)
        except Skip as s:
            await self._record(path, folder, "", st.st_size, mtime, "skipped", str(s), [])
            return "skipped"
        except ExtractFailed as f:
            await self._record(path, folder, "", st.st_size, mtime, "failed", str(f), [])
            return "failed"
        if known and known[3] == ex.sha256:
            await self.repo.touch_document(known[0], mtime)
            return "unchanged"
        chunks = await asyncio.to_thread(chunk, ex.text)
        await self._record(path, folder, ex.sha256, st.st_size, mtime, "indexed", None, chunks,
                           mime=ex.mime)  # fmt: skip
        return "indexed"

    async def _record(
        self,
        path: Path,
        folder: IndexedFolder,
        sha: str,
        size: int,
        mtime: str,
        status: str,
        error: str | None,
        chunks: list[tuple[str, int, int]],
        *,
        mime: str | None = None,
    ) -> None:
        await self.repo.put_document(
            path=str(path), folder_id=folder.id, project_id=folder.project_id, sha256=sha,
            size=size, mtime=mtime, mime=mime, status=status, error=error, chunks=chunks,
        )  # fmt: skip
