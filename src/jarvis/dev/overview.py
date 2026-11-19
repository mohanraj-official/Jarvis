"""Codebase overview and code search (FR-DEV-002). Pure functions run in worker threads.

Build outputs, VCS and environment folders are skipped by default; secret files are listed by
name only and never read. Overviews are cached per workspace and rebuilt when any folder's
modification time changes (cheap: folders only are stat-ed).
"""

from __future__ import annotations

import ast
import contextlib
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

EXCLUDED_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules", "__pycache__", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", ".tox", "dist", "build", ".idea", ".vs", ".vscode",
    "site-packages", ".uv", ".next", "target", "out", "coverage", "htmlcov", ".eggs",
}  # fmt: skip
LANGUAGES = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".mjs": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".jsx": "JavaScript", ".html": "HTML",
    ".css": "CSS", ".scss": "CSS", ".md": "Markdown", ".json": "JSON", ".toml": "TOML",
    ".yaml": "YAML", ".yml": "YAML", ".c": "C", ".h": "C", ".cpp": "C++", ".hpp": "C++",
    ".cs": "C#", ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rs": "Rust", ".rb": "Ruby",
    ".php": "PHP", ".sh": "Shell", ".ps1": "PowerShell", ".sql": "SQL", ".ipynb": "Notebook",
}  # fmt: skip
KEY_FILES = (
    "README.md", "README.rst", "README.txt", "pyproject.toml", "setup.py", "setup.cfg",
    "requirements.txt", "package.json", "Cargo.toml", "go.mod", "Makefile", "Dockerfile",
    ".gitignore", "LICENSE", "manage.py", "uv.lock", "pytest.ini", "tox.ini",
)  # fmt: skip
ENTRY_NAMES = ("__main__.py", "main.py", "app.py", "manage.py", "cli.py", "server.py", "index.html")
MAX_FILES = 20_000
MAX_SEARCH_FILE = 1_000_000


def walk(root: Path, is_sensitive=None, max_files: int = MAX_FILES):
    """(relative posix path, absolute path) of files, sorted, skipping excluded folders."""
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if d not in EXCLUDED_DIRS and not d.endswith(".egg-info")
        )
        base = Path(dirpath)
        for name in sorted(filenames):
            full = base / name
            if is_sensitive is not None and is_sensitive(full):
                continue
            count += 1
            if count > max_files:
                return
            yield full.relative_to(root).as_posix(), full


def signature(root: Path) -> tuple:
    """Folder mtimes plus the file names in each folder: changes when files are added, removed
    or renamed anywhere (folder mtimes alone missed a new file within the same tick)."""
    sig = []
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        with contextlib.suppress(OSError):
            sig.append((dirpath, Path(dirpath).stat().st_mtime_ns, hash(tuple(sorted(files)))))
    return tuple(sorted(sig))


@dataclass
class Overview:
    root: str
    files: int
    lines: int
    languages: list[tuple[str, int, int]]  # (language, files, lines)
    key_files: list[str]
    entry_points: list[str]
    tree: list[str]
    tests: int
    truncated: bool = False
    git: bool = False
    notes: list[str] = field(default_factory=list)

    def text(self, max_tree: int = 120) -> str:
        langs = ", ".join(
            f"{name} {n} files/{lines} lines" for name, n, lines in self.languages[:8]
        )
        out = [
            f"Project {Path(self.root).name}: {self.files} files, {self.lines} lines; {langs}.",
            f"Key files: {', '.join(self.key_files) or 'none'}.",
            f"Entry points: {', '.join(self.entry_points) or 'none found'}.",
            f"Test files: {self.tests}. Git repository: {'yes' if self.git else 'no'}.",
            "Tree:",
            *self.tree[:max_tree],
        ]
        if len(self.tree) > max_tree:
            out.append(f"… {len(self.tree) - max_tree} more entries")
        return "\n".join(out)


def build_overview(root: Path, is_sensitive=None, depth: int = 3) -> Overview:
    lang_files: Counter[str] = Counter()
    lang_lines: Counter[str] = Counter()
    files = lines = tests = 0
    tree_dirs: set[str] = set()
    tree: list[str] = []
    entry: list[str] = []
    truncated = False
    for rel, full in walk(root, is_sensitive):
        files += 1
        parts = rel.split("/")
        for i in range(1, min(len(parts), depth)):
            d = "/".join(parts[:i]) + "/"
            if d not in tree_dirs:
                tree_dirs.add(d)
                tree.append("  " * (i - 1) + parts[i - 1] + "/")
        if len(parts) <= depth:
            tree.append("  " * (len(parts) - 1) + parts[-1])
        lang = LANGUAGES.get(full.suffix.lower())
        name = parts[-1]
        if name.startswith("test_") or name.endswith("_test.py") or "/tests/" in f"/{rel}":
            tests += 1 if full.suffix == ".py" else 0
        if name in ENTRY_NAMES and len(parts) <= 3:
            entry.append(rel)
        if lang:
            lang_files[lang] += 1
            try:
                if full.stat().st_size < MAX_SEARCH_FILE:
                    with full.open("rb") as fh:
                        n = sum(1 for _ in fh)
                    lang_lines[lang] += n
                    lines += n
            except OSError:
                pass
    else:
        truncated = files >= MAX_FILES
    entry += _pyproject_scripts(root)
    key = [k for k in KEY_FILES if (root / k).exists()]
    languages = sorted(((lang, lang_files[lang], lang_lines[lang]) for lang in lang_files),
                       key=lambda x: -x[2])  # fmt: skip
    return Overview(str(root), files, lines, languages, key, entry, tree, tests, truncated,
                    (root / ".git").exists())  # fmt: skip


def _pyproject_scripts(root: Path) -> list[str]:
    p = root / "pyproject.toml"
    if not p.is_file():
        return []
    try:
        import tomllib

        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    scripts = data.get("project", {}).get("scripts", {})
    return [f"{k} = {v}" for k, v in scripts.items()]


@dataclass
class Match:
    path: str
    line: int
    text: str


def search(root: Path, pattern: str, *, regex: bool = False, case: bool = False,
           glob: str | None = None, max_results: int = 200, is_sensitive=None) -> tuple[list[Match], bool]:  # fmt: skip
    """Literal or regex search over text files. Returns (matches, truncated)."""
    flags = 0 if case else re.IGNORECASE
    try:
        rx = re.compile(pattern if regex else re.escape(pattern), flags)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression: {exc}") from None
    out: list[Match] = []
    for rel, full in walk(root, is_sensitive):
        if glob and not Path(rel).match(glob):
            continue
        try:
            if full.stat().st_size > MAX_SEARCH_FILE:
                continue
            data = full.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:4096]:
            continue
        text = data.decode("utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), start=1):
            if rx.search(line):
                out.append(Match(rel, i, line.strip()[:240]))
                if len(out) >= max_results:
                    return out, True
    return out, False


@dataclass
class Symbol:
    path: str
    line: int
    kind: str  # class | function | method
    name: str
    signature: str


def python_symbols(
    root: Path, name: str | None = None, is_sensitive=None, max_results: int = 200
) -> list[Symbol]:
    """Python definitions (``ast``); ``name`` filters by case-insensitive substring."""
    out: list[Symbol] = []
    q = (name or "").lower()
    for rel, full in walk(root, is_sensitive):
        if full.suffix != ".py":
            continue
        try:
            tree = ast.parse(full.read_text(encoding="utf-8", errors="replace"))
        except (SyntaxError, ValueError, OSError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                if q and q not in node.name.lower():
                    continue
                kind = "class" if isinstance(node, ast.ClassDef) else "function"
                sig = node.name
                if not isinstance(node, ast.ClassDef):
                    sig += "(" + ", ".join(a.arg for a in node.args.args) + ")"
                out.append(Symbol(rel, node.lineno, kind, node.name, sig))
                if len(out) >= max_results:
                    return out
    return out


def read_numbered(
    path: Path, start: int = 1, end: int | None = None, max_lines: int = 400
) -> tuple[str, int, bool]:
    """File text with line numbers (what models need to quote exact lines)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    end = min(len(lines), end or len(lines), start - 1 + max_lines)
    width = len(str(end))
    body = "\n".join(f"{i:>{width}}| {lines[i - 1]}" for i in range(max(1, start), end + 1))
    return body, len(lines), end < len(lines)
