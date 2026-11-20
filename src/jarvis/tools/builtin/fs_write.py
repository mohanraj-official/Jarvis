"""File-changing tools (level 2): fs.write_text, fs.create_dir, fs.copy, fs.move, fs.rename,
fs.delete (Recycle Bin), fs.delete_permanent and fs.undo (FR-SYS-004/005/006).

Rules shared by all of them:
- They only receive canonical paths already checked by PathGuard (the executor replaces them).
- Nothing is ever overwritten silently. Copy/move/rename refuse an existing target; writing
  over an existing file needs ``overwrite=true`` and sends the old version to the Recycle Bin.
- Batches (≤ ``Limits.max_batch_files``) preview every item, run item by item so they can be
  paused or cancelled, and journal each completed step for ``fs.undo``.
- All file-system work runs in worker threads (``_sync`` helpers); the async code only awaits
  them and the cancel/pause checkpoints, so the core loop never blocks on the disk.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import (
    ActionPreview,
    ExecutionContext,
    PermissionLevel,
    PreviewItem,
    RiskFlag,
    StrictModel,
    ToolSpec,
)
from jarvis.tools.base import Tool
from jarvis.tools.builtin.winshell import in_com_thread, os_error, recycle
from jarvis.tools.limits import Limits
from jarvis.tools.undo import JournalEntry, UndoStore

MAX_TEXT = 1_000_000
to_thread = asyncio.to_thread


def _size(p: Path) -> int | None:
    try:
        return p.stat().st_size if p.is_file() else None
    except OSError:
        return None


async def _checkpoint(ctx: ExecutionContext, i: int, total: int, label: str) -> None:
    if ctx.cancel is not None and ctx.cancel.cancelled:
        raise asyncio.CancelledError
    if ctx.pause_point is not None:
        await ctx.pause_point()
    ctx.progress(i / total if total else None, label)


def _check_batch(n: int, limits: Limits) -> None:
    if n > limits.max_batch_files:
        raise JarvisError.of(
            ErrorCode.RESOURCE_LIMIT,
            f"{n} items is more than the limit of {limits.max_batch_files} per action.",
            hint="Split the work into smaller groups.",
        )


# -- write / mkdir ----------------------------------------------------------------------------
class WriteArgs(StrictModel):
    path: str
    text: str = Field(max_length=MAX_TEXT)
    overwrite: bool = False
    append: bool = False


class WriteResult(BaseModel):
    path: str
    bytes_written: int
    created: bool
    previous_version_in_recycle_bin: bool = False


def _write_preview_sync(args: WriteArgs) -> ActionPreview:
    p = Path(args.path)
    exists = p.exists()
    if exists and args.append:
        action = "append"
    elif exists:
        action = (
            "replace (old version to the Recycle Bin)" if args.overwrite else "refused: file exists"
        )
    else:
        action = "create"
    first = args.text[:120].replace("\n", " ⏎ ")
    return ActionPreview(
        summary=f"{action.capitalize()}: {p.name} ({len(args.text)} characters)",
        items=[
            PreviewItem(
                action=action, target=str(p), size=len(args.text.encode()), warning=first or None
            )
        ],
        reversible=not exists or args.append,
    )


def _write_check_sync(args: WriteArgs) -> bool:
    """Validate the target; returns whether it exists."""
    p = Path(args.path)
    exists = p.exists()
    if exists and p.is_dir():
        raise JarvisError.of(ErrorCode.CONFLICT, f"{p} is a folder.")
    if exists and not (args.overwrite or args.append):
        raise JarvisError.of(
            ErrorCode.CONFLICT, f"{p} already exists.", hint="Ask again with overwrite or append."
        )
    if not p.parent.is_dir():
        raise JarvisError.of(ErrorCode.NOT_FOUND, f"The folder {p.parent} does not exist.")
    return exists


def _write_sync(path: str, text: str, append: bool) -> None:
    """Never leaves a half-written file (Phase 17 fault injection: disk full mid-write). A new
    file is written next to the target and moved into place; a failed append is cut back."""
    p = Path(path)
    if append:
        before = p.stat().st_size if p.exists() else None
        try:
            with p.open("a", encoding="utf-8", newline="") as fh:
                fh.write(text)
        except OSError:
            if before is None:
                p.unlink(missing_ok=True)
            else:
                os.truncate(p, before)
            raise
        return
    tmp = p.with_name(f".{p.name}.jarvis-partial")
    try:
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        tmp.replace(p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class FsWriteText(Tool):
    spec = ToolSpec(
        name="fs.write_text",
        title="Write a text file",
        description="Create a UTF-8 text file, or append to one. Replacing an existing file needs "
        "overwrite=true; its old version goes to the Recycle Bin.",
        input_model=WriteArgs,
        output_model=WriteResult,
        level=PermissionLevel.NORMAL,
        supports_preview=True,
        timeout_s=30,
        path_args=(("path", "write"),),
    )

    async def preview(self, args: WriteArgs, ctx: ExecutionContext) -> ActionPreview:
        return await to_thread(_write_preview_sync, args)

    async def run(self, args: WriteArgs, ctx: ExecutionContext) -> WriteResult:
        exists = await to_thread(_write_check_sync, args)
        recycled = False
        try:
            if exists and args.overwrite and not args.append:
                await in_com_thread(recycle, [args.path])
                recycled = True
            await to_thread(_write_sync, args.path, args.text, args.append)
        except OSError as exc:
            raise os_error(exc, args.path) from None
        return WriteResult(
            path=args.path,
            bytes_written=len(args.text.encode()),
            created=not exists,
            previous_version_in_recycle_bin=recycled,
        )


class DirArgs(StrictModel):
    path: str


class DirResult(BaseModel):
    path: str
    created: bool


def _mkdir_sync(path: str) -> bool:
    p = Path(path)
    if p.is_dir():
        return False
    try:
        p.mkdir(parents=True)
    except OSError as exc:
        raise os_error(exc, path) from None
    return True


class FsCreateDir(Tool):
    spec = ToolSpec(
        name="fs.create_dir",
        title="Create a folder",
        description="Create a folder (and missing parent folders) inside an authorised location.",
        input_model=DirArgs,
        output_model=DirResult,
        level=PermissionLevel.NORMAL,
        timeout_s=10,
        path_args=(("path", "write"),),
    )

    async def run(self, args: DirArgs, ctx: ExecutionContext) -> DirResult:
        return DirResult(path=args.path, created=await to_thread(_mkdir_sync, args.path))


# -- copy / move / rename (batch, undoable) -------------------------------------------------
class Pair(StrictModel):
    source: str
    target: str  # full path of the new location, including the name


class BatchArgs(StrictModel):
    items: list[Pair] = Field(min_length=1, max_length=5000)
    create_folders: bool = True  # create missing target folders


class BatchResult(BaseModel):
    done: int
    skipped: list[str] = []
    undo_id: str | None = None


def _do_move(src: Path, dst: Path) -> None:
    shutil.move(str(src), str(dst))


def _do_copy(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        shutil.copy2(src, dst)


def _batch_step_sync(
    op: str, source: str, target: str, create_folders: bool
) -> tuple[str | None, list[JournalEntry]]:
    """One item. Returns (skip reason or None, journal entries for what was done)."""
    src, dst = Path(source), Path(target)
    if not src.exists():
        return f"{src}: missing", []
    if dst.exists():
        return f"{dst}: already exists", []
    entries: list[JournalEntry] = []
    if not dst.parent.exists():
        if not create_folders:
            return f"{dst.parent}: folder missing", []
        missing = [p for p in [dst.parent, *dst.parent.parents] if not p.exists()]
        dst.parent.mkdir(parents=True)
        entries += [JournalEntry(op="mkdir", target=str(p)) for p in reversed(missing)]
    try:
        (_do_move if op == "move" else _do_copy)(src, dst)
    except OSError as exc:
        return f"{src}: {os_error(exc, str(src)).info.message}", entries
    entries.append(JournalEntry(op=op, target=str(dst), source=str(src)))  # type: ignore[arg-type]
    return None, entries


def _batch_preview_sync(op: str, verb: str, args: BatchArgs) -> ActionPreview:
    items = []
    for it in args.items:
        src, dst = Path(it.source), Path(it.target)
        warning = None
        if not src.exists():
            warning = "source missing: will be skipped"
        elif dst.exists():
            warning = "target exists: will be skipped (nothing is overwritten)"
        items.append(
            PreviewItem(
                action=op, source=str(src), target=str(dst), size=_size(src), warning=warning
            )
        )
    folders = len({str(Path(i.target).parent) for i in args.items})
    return ActionPreview(
        summary=f"{verb} {len(args.items)} item(s) into {folders} folder(s)",
        items=items,
        reversible=True,
    )


class _Batch(Tool):
    op = "move"
    verb = "Move"

    def __init__(self, limits: Limits, undo: UndoStore) -> None:
        self.limits = limits
        self.undo = undo

    async def preview(self, args: BatchArgs, ctx: ExecutionContext) -> ActionPreview:
        _check_batch(len(args.items), self.limits)
        return await to_thread(_batch_preview_sync, self.op, self.verb, args)

    async def run(self, args: BatchArgs, ctx: ExecutionContext) -> BatchResult:
        return await self._execute(args, ctx)

    async def _execute(self, args: BatchArgs, ctx: ExecutionContext) -> BatchResult:
        _check_batch(len(args.items), self.limits)
        entries: list[JournalEntry] = []
        done, skipped = 0, []
        undo_id = None
        try:
            for i, it in enumerate(args.items):
                await _checkpoint(ctx, i, len(args.items), f"{self.verb} {Path(it.source).name}")
                reason, step = await to_thread(
                    _batch_step_sync, self.op, it.source, it.target, args.create_folders
                )
                entries += step
                if reason:
                    skipped.append(reason)
                else:
                    done += 1
        finally:
            if entries:  # also after a cancel or failure: journal what was really done
                undo_id = await asyncio.shield(
                    self.undo.add(
                        self.spec.name, ctx.call_id, f"{self.verb} {done} item(s)", entries
                    )
                )
        ctx.progress(1.0, f"{self.verb}: {done} done, {len(skipped)} skipped")
        return BatchResult(done=done, skipped=skipped[:100], undo_id=undo_id)


class FsMove(_Batch):
    op, verb = "move", "Move"
    spec = ToolSpec(
        name="fs.move",
        title="Move files",
        description="Move files/folders to new full paths (batch, max 500). Never overwrites; "
        "shows a preview first and can be undone with fs.undo.",
        input_model=BatchArgs,
        output_model=BatchResult,
        level=PermissionLevel.NORMAL,
        supports_preview=True,
        undoable=True,
        batch=True,
        timeout_s=1800,
        path_args=(("items[].source", "delete"), ("items[].target", "write")),
    )


class FsCopy(_Batch):
    op, verb = "copy", "Copy"
    spec = ToolSpec(
        name="fs.copy",
        title="Copy files",
        description="Copy files/folders to new full paths (batch, max 500). Never overwrites; "
        "shows a preview first and can be undone with fs.undo (copies go to the Recycle Bin).",
        input_model=BatchArgs,
        output_model=BatchResult,
        level=PermissionLevel.NORMAL,
        supports_preview=True,
        undoable=True,
        batch=True,
        timeout_s=1800,
        path_args=(("items[].source", "read"), ("items[].target", "write")),
    )


class RenameArgs(StrictModel):
    path: str
    new_name: str = Field(min_length=1, max_length=255)

    @field_validator("new_name")
    @classmethod
    def _plain_name(cls, v: str) -> str:
        if (
            any(ch in v for ch in '\\/:*?"<>|')
            or v.strip() != v
            or v.endswith(".")
            or v in (".", "..")
        ):
            raise ValueError(
                'a new name cannot contain \\ / : * ? " < > | or end with a dot or space'
            )
        return v


def _rename_sync(path: str, new_name: str) -> str:
    p = Path(path)
    dst = p.with_name(new_name)
    if not p.exists():
        raise JarvisError.of(ErrorCode.NOT_FOUND, f"{p} does not exist.")
    if dst.exists() and os.path.normcase(str(dst)) != os.path.normcase(str(p)):
        raise JarvisError.of(ErrorCode.CONFLICT, f"{dst.name} already exists in that folder.")
    try:
        p.rename(dst)
    except OSError as exc:
        raise os_error(exc, str(p)) from None
    return str(dst)


class FsRename(Tool):
    spec = ToolSpec(
        name="fs.rename",
        title="Rename a file or folder",
        description="Rename one file or folder in place (new name only, no folders). Never "
        "overwrites; can be undone with fs.undo.",
        input_model=RenameArgs,
        output_model=BatchResult,
        level=PermissionLevel.NORMAL,
        supports_preview=True,
        undoable=True,
        timeout_s=10,
        path_args=(("path", "delete"),),
    )

    def __init__(self, undo: UndoStore) -> None:
        self.undo_store = undo

    async def preview(self, args: RenameArgs, ctx: ExecutionContext) -> ActionPreview:
        p = Path(args.path)
        return ActionPreview(
            summary=f"Rename {p.name} → {args.new_name}",
            items=[
                PreviewItem(action="rename", source=str(p), target=str(p.with_name(args.new_name)))
            ],
        )

    async def run(self, args: RenameArgs, ctx: ExecutionContext) -> BatchResult:
        dst = await to_thread(_rename_sync, args.path, args.new_name)
        jid = await self.undo_store.add(
            self.spec.name,
            ctx.call_id,
            f"Rename {Path(args.path).name} → {args.new_name}",
            [JournalEntry(op="move", target=dst, source=args.path)],
        )
        return BatchResult(done=1, undo_id=jid)


# -- delete ----------------------------------------------------------------------------------
class DeleteArgs(StrictModel):
    paths: list[str] = Field(min_length=1, max_length=5000)


class DeleteResult(BaseModel):
    deleted: int
    skipped: list[str] = []
    to_recycle_bin: bool


def _remove_sync(path: str) -> None:
    p = Path(path)
    if p.is_dir() and not p.is_symlink() and not p.is_junction():
        shutil.rmtree(p)
    else:
        p.unlink()


def _existing_sync(paths: list[str]) -> list[str]:
    return [p for p in paths if Path(p).exists()]


def _delete_preview_sync(paths: list[str], permanent: bool) -> ActionPreview:
    action = "delete permanently" if permanent else "to the Recycle Bin"
    items = [
        PreviewItem(
            action=action,
            source=p,
            size=_size(Path(p)),
            warning=None if Path(p).exists() else "missing: will be skipped",
        )
        for p in paths
    ]
    where = "permanently (cannot be undone)" if permanent else "to the Recycle Bin"
    return ActionPreview(
        summary=f"Delete {len(paths)} item(s) {where}", items=items, reversible=not permanent
    )


class FsDelete(Tool):
    spec = ToolSpec(
        name="fs.delete",
        title="Move to the Recycle Bin",
        description="Move files/folders to the Recycle Bin (recoverable there). Shows every item "
        "first. Max 500 per call.",
        input_model=DeleteArgs,
        output_model=DeleteResult,
        level=PermissionLevel.NORMAL,
        risks=frozenset({RiskFlag.DESTRUCTIVE}),
        supports_preview=True,
        batch=True,
        timeout_s=600,
        path_args=(("paths[]", "delete"),),
    )
    permanent = False

    def __init__(self, limits: Limits) -> None:
        self.limits = limits

    async def preview(self, args: DeleteArgs, ctx: ExecutionContext) -> ActionPreview:
        _check_batch(len(args.paths), self.limits)
        return await to_thread(_delete_preview_sync, args.paths, self.permanent)

    async def run(self, args: DeleteArgs, ctx: ExecutionContext) -> DeleteResult:
        _check_batch(len(args.paths), self.limits)
        existing = await to_thread(_existing_sync, args.paths)
        skipped = [f"{p}: missing" for p in args.paths if p not in existing]
        done = 0
        for i in range(0, len(existing), 50):  # chunks: cancellable, with progress
            chunk = existing[i : i + 50]
            await _checkpoint(ctx, i, len(existing), f"Deleting {len(chunk)} item(s)")
            if not self.permanent:
                await in_com_thread(recycle, chunk)
                done += len(chunk)
                continue
            for p in chunk:
                try:
                    await to_thread(_remove_sync, p)
                    done += 1
                except OSError as exc:
                    skipped.append(f"{p}: {os_error(exc, p).info.message}")
        return DeleteResult(deleted=done, skipped=skipped[:100], to_recycle_bin=not self.permanent)


class FsDeletePermanent(FsDelete):
    permanent = True
    spec = ToolSpec(
        name="fs.delete_permanent",
        title="Delete permanently",
        description="Permanently delete files/folders, bypassing the Recycle Bin. Cannot be "
        "undone; always asks. Prefer fs.delete.",
        input_model=DeleteArgs,
        output_model=DeleteResult,
        level=PermissionLevel.NORMAL,
        risks=frozenset({RiskFlag.DESTRUCTIVE, RiskFlag.IRREVERSIBLE}),
        supports_preview=True,
        batch=True,
        timeout_s=600,
        path_args=(("paths[]", "delete"),),
    )


# -- undo ------------------------------------------------------------------------------------
class UndoArgs(StrictModel):
    undo_id: str = Field(min_length=8, max_length=64)


class UndoResult(BaseModel):
    reverted: int
    skipped: list[str] = []
    status: str


class FsUndo(Tool):
    """Reverses a journal. Paths come from JARVIS's own journal, not from the caller, and each
    one is checked again by PathGuard before anything is touched."""

    spec = ToolSpec(
        name="fs.undo",
        title="Undo a file change",
        description="Undo an earlier move, copy or rename by its undo_id. Never overwrites; "
        "anything whose original place is taken again is skipped.",
        input_model=UndoArgs,
        output_model=UndoResult,
        level=PermissionLevel.NORMAL,
        supports_preview=True,
        batch=True,
        timeout_s=1800,
    )

    def __init__(self, undo: UndoStore, guard) -> None:
        self.undo_store = undo
        self.guard = guard

    async def _journal(self, args: UndoArgs):
        j = await self.undo_store.get(args.undo_id)
        if j is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "There is no such undo record.")
        if j.status == "undone":
            raise JarvisError.of(ErrorCode.CONFLICT, "That change was already undone.")
        return j

    async def preview(self, args: UndoArgs, ctx: ExecutionContext) -> ActionPreview:
        j = await self._journal(args)
        names = {
            "copy": "remove copy (Recycle Bin)",
            "mkdir": "remove folder if empty",
            "move": "move back",
        }
        items = [
            PreviewItem(action=names[e.op], source=e.target, target=e.source)
            for e in reversed(j.entries)
        ]
        return ActionPreview(summary=f"Undo: {j.summary}", items=items, reversible=False)

    def _allowed(self, path: str, access: str) -> bool:
        return self.guard.check(path, access).verdict == "inside"

    def _step_sync(self, e: JournalEntry) -> str | None:
        """Revert one entry (copies excluded: they need the COM thread). Returns a skip reason."""
        dst = Path(e.target)
        if e.op == "mkdir":
            if dst.is_dir() and not any(dst.iterdir()) and self._allowed(e.target, "delete"):
                dst.rmdir()
            return None
        if not dst.exists():
            return f"{dst}: no longer there"
        if not self._allowed(e.target, "delete"):
            return f"{dst}: not in an authorised read-and-change location now"
        src = Path(e.source or "")
        if src.exists():
            return f"{src}: something is there again"
        if not self._allowed(str(src), "write"):
            return f"{src}: not in an authorised read-and-change location now"
        src.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dst), str(src))
        return None

    def _copy_check_sync(self, e: JournalEntry) -> str | None:
        if not Path(e.target).exists():
            return f"{e.target}: no longer there"
        if not self._allowed(e.target, "delete"):
            return f"{e.target}: not in an authorised read-and-change location now"
        return None

    async def run(self, args: UndoArgs, ctx: ExecutionContext) -> UndoResult:
        j = await self._journal(args)
        reverted, skipped = 0, []
        entries = list(reversed(j.entries))
        for i, e in enumerate(entries):
            await _checkpoint(ctx, i, len(entries), "Undoing")
            try:
                if e.op == "copy":
                    reason = await to_thread(self._copy_check_sync, e)
                    if reason is None:
                        await in_com_thread(recycle, [e.target])
                else:
                    reason = await to_thread(self._step_sync, e)
            except OSError as exc:
                reason = f"{e.target}: {os_error(exc, e.target).info.message}"
            if reason:
                skipped.append(reason)
            elif e.op != "mkdir":
                reverted += 1
        status = "undone" if not skipped else "partial"
        await self.undo_store.mark(j.id, status)
        return UndoResult(reverted=reverted, skipped=skipped[:100], status=status)


# -- organise by type (one call for the common "sort my folder" request) ----------------------
CATEGORIES: dict[str, set[str]] = {
    "Documents": {
        ".pdf",
        ".doc",
        ".docx",
        ".odt",
        ".rtf",
        ".txt",
        ".md",
        ".xls",
        ".xlsx",
        ".ods",
        ".csv",
        ".ppt",
        ".pptx",
        ".odp",
        ".epub",
    },
    "Images": {
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".bmp",
        ".webp",
        ".heic",
        ".svg",
        ".tif",
        ".tiff",
        ".ico",
    },
    "Videos": {".mp4", ".mkv", ".mov", ".avi", ".wmv", ".webm", ".m4v"},
    "Audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"},
    "Installers": {".exe", ".msi", ".msix", ".appx"},
    "Code": {
        ".py",
        ".js",
        ".ts",
        ".java",
        ".c",
        ".cpp",
        ".cs",
        ".go",
        ".rs",
        ".html",
        ".css",
        ".json",
        ".xml",
        ".yaml",
        ".yml",
        ".toml",
        ".sql",
        ".ps1",
        ".sh",
        ".ipynb",
    },
}
_EXT_TO_CATEGORY = {ext: cat for cat, exts in CATEGORIES.items() for ext in exts}


class OrganizeArgs(StrictModel):
    path: str = Field(description="Folder whose files should be sorted into type subfolders")


def organize_plan(folder: str) -> list[Pair]:
    r"""Moves for every file directly in ``folder`` into <folder>\<Category>\<name>.
    Hidden files and files already in place are left alone; nothing is overwritten (moves
    whose target exists are previewed and then skipped)."""
    root = Path(folder)
    if not root.is_dir():
        raise JarvisError.of(ErrorCode.NOT_FOUND, f"{folder} is not a folder.")
    plan = []
    for p in sorted(root.iterdir(), key=lambda x: x.name.casefold()):
        if not p.is_file() or p.name.startswith("."):
            continue
        cat = _EXT_TO_CATEGORY.get(p.suffix.casefold(), "Other")
        plan.append(Pair(source=str(p), target=str(root / cat / p.name)))
    return plan


class FsOrganize(_Batch):
    op, verb = "move", "Sort"
    spec = ToolSpec(
        name="fs.organize",
        title="Sort a folder by file type",
        description="Sort the files in one folder into subfolders by type (Documents, Images, "
        "Videos, Audio, Archives, Installers, Code, Other). Shows every move first; never "
        "overwrites; can be undone with fs.undo. Use this for 'organise/sort my folder'.",
        input_model=OrganizeArgs,
        output_model=BatchResult,
        level=PermissionLevel.NORMAL,
        supports_preview=True,
        undoable=True,
        batch=True,
        timeout_s=1800,
        path_args=(("path", "delete"),),
    )

    async def _batch(self, args: OrganizeArgs) -> BatchArgs:
        plan = await to_thread(organize_plan, args.path)
        if not plan:
            raise JarvisError.of(
                ErrorCode.NOT_FOUND, f"There are no files to sort directly in {args.path}."
            )
        return BatchArgs(items=plan, create_folders=True)

    async def preview(self, args: OrganizeArgs, ctx: ExecutionContext) -> ActionPreview:  # type: ignore[override]
        return await super().preview(await self._batch(args), ctx)

    async def run(self, args: OrganizeArgs, ctx: ExecutionContext) -> BatchResult:  # type: ignore[override]
        return await self._execute(await self._batch(args), ctx)
