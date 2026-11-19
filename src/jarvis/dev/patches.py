"""Patches (FR-DEV-003): parse and validate unified diffs, build diffs from simple edits, apply
with backups, revert.

Rules (prompt 11 §8.4, §10):
- every path is relative to the workspace, stays inside it, never touches ``.git/`` or a
  secret file (``.env``, keys …) and never a path outside the workspace through ``..`` or links;
- the file must not have changed since the proposal was made (SHA-256), else ``E_CONFLICT``;
- hunks must apply cleanly: their old lines must match the file exactly. Small models get line
  numbers wrong, so a hunk is located by its content (the stated line number only breaks ties);
  ambiguous or missing context is an error — never fuzzy;
- applying backs up the originals to ``<backups>/patches/<id>/`` and writes atomically;
  revert restores them (refused if the file changed again after the patch).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

from jarvis.contracts.errors import ErrorCode, JarvisError

MAX_PATCH_FILES = 20
MAX_FILE_BYTES = 2 * 2**20
BLOCKED_PARTS = {".git"}
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    lines: list[str]  # each starts with " ", "-" or "+"

    @property
    def old(self) -> list[str]:
        return [ln[1:] for ln in self.lines if ln[:1] in (" ", "-")]

    @property
    def new(self) -> list[str]:
        return [ln[1:] for ln in self.lines if ln[:1] in (" ", "+")]


@dataclass
class FilePatch:
    path: str  # workspace-relative, forward slashes
    hunks: list[Hunk] = field(default_factory=list)
    create: bool = False
    delete: bool = False


def _clean_path(raw: str) -> str:
    raw = raw.strip().split("\t")[0].strip()
    if raw.startswith(("a/", "b/")):
        raw = raw[2:]
    return raw


def parse_unified_diff(text: str) -> list[FilePatch]:
    """Parse ``--- a/x / +++ b/x / @@`` blocks. Raises ``E_VALIDATION`` on malformed input."""
    lines = text.replace("\r\n", "\n").split("\n")
    patches: list[FilePatch] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("--- "):
            if i + 1 >= len(lines) or not lines[i + 1].startswith("+++ "):
                raise JarvisError.of(
                    ErrorCode.VALIDATION, f"Diff line {i + 1}: '---' without '+++'."
                )
            old, new = _clean_path(line[4:]), _clean_path(lines[i + 1][4:])
            fp = FilePatch(path=new if new != "/dev/null" else old,
                           create=old == "/dev/null", delete=new == "/dev/null")  # fmt: skip
            i += 2
            while i < len(lines) and lines[i].startswith("@@"):
                m = _HUNK.match(lines[i])
                if not m:
                    raise JarvisError.of(
                        ErrorCode.VALIDATION, f"Diff line {i + 1}: bad hunk header."
                    )
                h = Hunk(
                    int(m.group(1)), int(m.group(2) or 1), int(m.group(3)), int(m.group(4) or 1), []
                )
                i += 1
                while i < len(lines) and not lines[i].startswith(("@@", "--- ", "diff ")):
                    ln = lines[i]
                    if ln.startswith("\\"):  # "\ No newline at end of file"
                        i += 1
                        continue
                    if ln == "" and i == len(lines) - 1:
                        break
                    if ln[:1] not in (" ", "-", "+"):
                        if ln == "":
                            ln = " "  # an empty context line whose leading space was stripped
                        else:
                            raise JarvisError.of(
                                ErrorCode.VALIDATION,
                                f"Diff line {i + 1}: expected ' ', '-' or '+'.",
                            )
                    h.lines.append(ln)
                    i += 1
                if not h.lines:
                    raise JarvisError.of(ErrorCode.VALIDATION, "A hunk has no lines.")
                fp.hunks.append(h)
            if not fp.hunks and not fp.delete:
                raise JarvisError.of(ErrorCode.VALIDATION, f"No changes for {fp.path}.")
            patches.append(fp)
            continue
        i += 1
    if not patches:
        raise JarvisError.of(
            ErrorCode.VALIDATION, "That is not a unified diff (no '--- a/… / +++ b/…' lines)."
        )
    return patches


def check_rel_path(root: Path, rel: str, is_sensitive=None) -> Path:
    """Workspace-relative path → absolute path inside ``root``; refuses escapes, ``.git`` and
    secret files."""
    if not rel or "\x00" in rel:
        raise JarvisError.of(ErrorCode.VALIDATION, "Empty file path in the patch.")
    p = PurePosixPath(rel.replace("\\", "/"))
    if p.is_absolute() or re.match(r"^[A-Za-z]:", rel) or ".." in p.parts:
        raise JarvisError.of(
            ErrorCode.PERMISSION_DENIED, f"{rel}: paths must stay inside the project."
        )
    if any(part.lower() in BLOCKED_PARTS for part in p.parts):
        raise JarvisError.of(ErrorCode.PERMISSION_DENIED, f"{rel}: JARVIS never edits .git.")
    full = (root / Path(*p.parts)).resolve()
    root_r = root.resolve()
    if full != root_r and root_r not in full.parents:
        raise JarvisError.of(ErrorCode.PERMISSION_DENIED, f"{rel} points outside the project.")
    if is_sensitive is not None:
        why = is_sensitive(full)
        if why:
            raise JarvisError.of(
                ErrorCode.PERMISSION_DENIED, f"{rel} is {why}; JARVIS does not edit it."
            )
    return full


def _find(lines: list[str], block: list[str], hint: int) -> int:
    """Index where ``block`` occurs in ``lines``; the occurrence nearest ``hint`` if several
    are equally plausible is NOT chosen silently: ambiguity is an error."""
    if not block:
        return min(max(hint, 0), len(lines))
    n = len(block)
    hits = [i for i in range(len(lines) - n + 1) if lines[i : i + n] == block]
    if not hits:
        stripped = [b.rstrip() for b in block]
        hits = [i for i in range(len(lines) - n + 1)
                if [x.rstrip() for x in lines[i : i + n]] == stripped]  # fmt: skip
    if not hits:
        raise JarvisError.of(
            ErrorCode.CONFLICT,
            "A change does not match the file (the lines to replace were not found).",
            hint="Read the file again and propose the change from its current text.",
        )
    if len(hits) > 1:
        exact = [h for h in hits if h == hint]
        if exact:
            return exact[0]
        raise JarvisError.of(
            ErrorCode.CONFLICT,
            "A change matches several places in the file; include more surrounding lines.",
        )
    return hits[0]


def apply_hunks(text: str, hunks: list[Hunk]) -> str:
    """Apply hunks to ``text`` strictly (exact old lines, located by content). Windows line
    endings are kept: the file is compared and rebuilt in its own style."""
    if "\r\n" in text:
        return _apply_lf(text.replace("\r\n", "\n"), hunks).replace("\n", "\r\n")
    return _apply_lf(text, hunks)


def _apply_lf(text: str, hunks: list[Hunk]) -> str:
    trailing_nl = text.endswith("\n") or text == ""
    lines = text.split("\n")
    if trailing_nl and lines and lines[-1] == "":
        lines = lines[:-1]
    offset = 0
    for h in hunks:
        at = _find(lines, h.old, h.old_start - 1 + offset)
        lines[at : at + len(h.old)] = h.new
        offset += len(h.new) - len(h.old)
    out = "\n".join(lines)
    return out + ("\n" if trailing_nl and lines else "")


def make_diff(path: str, old: str, new: str) -> str:
    a = old.splitlines(keepends=True)
    b = new.splitlines(keepends=True)
    if a and not a[-1].endswith("\n"):
        a[-1] += "\n"
    if b and not b[-1].endswith("\n"):
        b[-1] += "\n"
    return "".join(difflib.unified_diff(a, b, f"a/{path}" if old or not new else "/dev/null",
                                        f"b/{path}" if new else "/dev/null", n=3))  # fmt: skip


def edit_to_new_text(text: str, find: str, replace: str) -> str:
    """One search/replace edit (what small models get right): ``find`` must occur exactly once."""
    if not find:
        raise JarvisError.of(ErrorCode.VALIDATION, "An edit needs the exact text to find.")
    if "\r\n" in text:
        out = edit_to_new_text(
            text.replace("\r\n", "\n"),
            find.replace("\r\n", "\n"),
            replace.replace("\r\n", "\n"),
        )
        return out.replace("\n", "\r\n")
    count = text.count(find)
    if count == 0:
        f2 = find.replace("\r\n", "\n")
        count = text.count(f2)
        find = f2
    if count == 0:
        raise JarvisError.of(
            ErrorCode.CONFLICT, "The text to replace was not found in the file.",
            hint="Copy the exact lines from dev.read_files (spaces matter).",
        )  # fmt: skip
    if count > 1:
        raise JarvisError.of(
            ErrorCode.CONFLICT, "The text to replace occurs more than once; include more lines."
        )
    return text.replace(find, replace, 1)


def sha256_text(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class FileChange:
    path: str
    old_sha: str | None  # None = new file
    new_content: str | None  # None = delete
    diff: str
    added: int = 0
    removed: int = 0


@dataclass
class PatchProposal:
    id: str
    workspace_id: str
    root: str
    summary: str
    files: list[FileChange]
    status: str = "proposed"  # proposed | applied | rejected | reverted
    applied_files: list[str] = field(default_factory=list)
    new_shas: dict[str, str] = field(default_factory=dict)

    @property
    def risk(self) -> str:
        if any(f.new_content is None for f in self.files):
            return "deletes files"
        lines = sum(f.added + f.removed for f in self.files)
        return "large" if lines > 200 or len(self.files) > 5 else "small"

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=1)

    @classmethod
    def from_json(cls, data: str) -> PatchProposal:
        d = json.loads(data)
        d["files"] = [FileChange(**f) for f in d["files"]]
        return cls(**d)


def _count(diff: str) -> tuple[int, int]:
    add = sum(1 for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    rem = sum(1 for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---"))
    return add, rem


def read_text_file(path: Path) -> tuple[str, bytes]:
    data = path.read_bytes()
    if len(data) > MAX_FILE_BYTES:
        raise JarvisError.of(ErrorCode.RESOURCE_LIMIT, f"{path.name} is too large to patch.")
    if b"\x00" in data[:8192]:
        raise JarvisError.of(ErrorCode.VALIDATION, f"{path.name} is a binary file.")
    try:
        return data.decode("utf-8"), data
    except UnicodeDecodeError:
        raise JarvisError.of(ErrorCode.VALIDATION, f"{path.name} is not UTF-8 text.") from None


def build_changes(root: Path, patches: list[FilePatch], is_sensitive=None) -> list[FileChange]:
    if len(patches) > MAX_PATCH_FILES:
        raise JarvisError.of(
            ErrorCode.RESOURCE_LIMIT, f"At most {MAX_PATCH_FILES} files per patch."
        )
    out: list[FileChange] = []
    for fp in patches:
        full = check_rel_path(root, fp.path, is_sensitive)
        rel = PurePosixPath(fp.path.replace("\\", "/")).as_posix()
        if fp.create:
            if full.exists():
                raise JarvisError.of(ErrorCode.CONFLICT, f"{rel} already exists.")
            new = apply_hunks("", fp.hunks)
            old_sha, old_text = None, ""
        else:
            if not full.is_file():
                raise JarvisError.of(ErrorCode.NOT_FOUND, f"{rel} does not exist.")
            old_text, raw = read_text_file(full)
            old_sha = sha256_text(raw)
            new = None if fp.delete else apply_hunks(old_text, fp.hunks)
        diff = make_diff(rel, old_text, new or "")
        add, rem = _count(diff)
        out.append(FileChange(rel, old_sha, new, diff, add, rem))
    return out


def build_changes_from_edits(root: Path, edits: list[dict], is_sensitive=None) -> list[FileChange]:
    """``edits``: [{path, find, replace}] or [{path, content}] (a new file)."""
    by_path: dict[str, tuple[str | None, str, str]] = {}  # rel -> (old_sha, old_text, new_text)
    for e in edits:
        rel = PurePosixPath(str(e.get("path", "")).replace("\\", "/")).as_posix()
        full = check_rel_path(root, rel, is_sensitive)
        if rel not in by_path:
            if full.is_file():
                text, raw = read_text_file(full)
                by_path[rel] = (sha256_text(raw), text, text)
            else:
                by_path[rel] = (None, "", "")
        old_sha, old_text, cur = by_path[rel]
        if "content" in e and e.get("content") is not None and not e.get("find"):
            if old_sha is not None:
                raise JarvisError.of(
                    ErrorCode.CONFLICT, f"{rel} exists: change it with find/replace."
                )
            cur = str(e["content"])
        else:
            if old_sha is None:
                raise JarvisError.of(ErrorCode.NOT_FOUND, f"{rel} does not exist.")
            cur = edit_to_new_text(cur, str(e.get("find", "")), str(e.get("replace", "")))
        by_path[rel] = (old_sha, old_text, cur)
    out = []
    for rel, (old_sha, old_text, new) in by_path.items():
        if new == old_text:
            continue
        diff = make_diff(rel, old_text, new)
        add, rem = _count(diff)
        out.append(FileChange(rel, old_sha, new, diff, add, rem))
    if not out:
        raise JarvisError.of(ErrorCode.VALIDATION, "The edits change nothing.")
    if len(out) > MAX_PATCH_FILES:
        raise JarvisError.of(
            ErrorCode.RESOURCE_LIMIT, f"At most {MAX_PATCH_FILES} files per patch."
        )
    return out


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.jarvis-tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def apply(proposal: PatchProposal, backup_dir: Path, only: set[str] | None = None,
          is_sensitive=None) -> list[str]:  # fmt: skip
    """Apply (all or ``only`` the listed files). Every file is checked before anything is
    written, so a conflict changes nothing."""
    root = Path(proposal.root)
    chosen = [f for f in proposal.files if only is None or f.path in only]
    if not chosen:
        raise JarvisError.of(ErrorCode.VALIDATION, "No files selected.")
    for f in chosen:
        full = check_rel_path(root, f.path, is_sensitive)
        if f.old_sha is None:
            if full.exists():
                raise JarvisError.of(ErrorCode.CONFLICT, f"{f.path} was created meanwhile.")
        else:
            if not full.is_file() or sha256_text(full.read_bytes()) != f.old_sha:
                raise JarvisError.of(
                    ErrorCode.CONFLICT, f"{f.path} changed since the patch was proposed.",
                    hint="Ask JARVIS to propose the change again.",
                )  # fmt: skip
    backup_dir.mkdir(parents=True, exist_ok=True)
    done: list[str] = []
    for f in chosen:
        full = check_rel_path(root, f.path, is_sensitive)
        if f.old_sha is not None:
            dest = backup_dir / f.path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(full.read_bytes())
        if f.new_content is None:
            full.unlink()
        else:
            _atomic_write(full, f.new_content)
            proposal.new_shas[f.path] = sha256_text(full.read_bytes())
        done.append(f.path)
    proposal.applied_files = done
    proposal.status = "applied"
    (backup_dir / "proposal.json").write_text(proposal.to_json(), encoding="utf-8")
    return done


def revert(proposal: PatchProposal, backup_dir: Path) -> list[str]:
    root = Path(proposal.root)
    if proposal.status != "applied":
        raise JarvisError.of(ErrorCode.CONFLICT, "Only an applied patch can be reverted.")
    files = {f.path: f for f in proposal.files}
    for rel in proposal.applied_files:
        full = check_rel_path(root, rel)
        f = files[rel]
        if f.new_content is not None:
            cur = sha256_text(full.read_bytes()) if full.is_file() else None
            if cur != proposal.new_shas.get(rel):
                raise JarvisError.of(
                    ErrorCode.CONFLICT, f"{rel} was changed after the patch; not reverted.",
                    hint=f"The original is in {backup_dir / rel}.",
                )  # fmt: skip
    for rel in proposal.applied_files:
        full = check_rel_path(root, rel)
        f = files[rel]
        if f.old_sha is None:
            full.unlink(missing_ok=True)
        else:
            _atomic_write(full, (backup_dir / rel).read_bytes().decode("utf-8"))
    proposal.status = "reverted"
    (backup_dir / "proposal.json").write_text(proposal.to_json(), encoding="utf-8")
    return list(proposal.applied_files)
