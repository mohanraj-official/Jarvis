"""Text extraction and chunking for document indexing (FR-MEM-006). Runs in worker threads.

Supported: plain text, Markdown and source code (``TEXT_SUFFIXES``), PDF (pypdf) and Word
``.docx`` (python-docx). Everything else, files over the size limit and files that look binary
are skipped with a reason. Extracted text is *untrusted content*.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from jarvis.chat.attachments import TEXT_SUFFIXES

INDEXABLE = TEXT_SUFFIXES | {".pdf", ".docx"}
MAX_FILE_BYTES = 20 * 2**20  # prompt 08 §8.5
MAX_TEXT_CHARS = 2_000_000  # a pathological text file is cut, not refused
CHUNK_CHARS = 1200
CHUNK_OVERLAP = 150
MAX_PDF_PAGES = 500

# Folders that are never worth indexing (and can be huge).
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".tox", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", "dist", "build", ".idea", ".vs", ".vscode", "site-packages",
    "$recycle.bin", ".uv",
}  # fmt: skip


class Skip(Exception):
    """The file is deliberately not indexed (reason in ``args[0]``)."""


class ExtractFailed(Exception):
    """The file should be indexable but could not be read (reason in ``args[0]``)."""


@dataclass
class Extracted:
    text: str
    sha256: str
    mime: str


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def extract(path: Path) -> Extracted:
    suffix = path.suffix.lower()
    if suffix not in INDEXABLE:
        raise Skip(f"{suffix or 'no extension'} files are not indexed")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ExtractFailed(f"cannot read: {exc.strerror or exc}") from None
    if size > MAX_FILE_BYTES:
        raise Skip(f"larger than {MAX_FILE_BYTES // 2**20} MB")
    try:
        digest = sha256_file(path)
        if suffix == ".pdf":
            return Extracted(_pdf(path), digest, "application/pdf")
        if suffix == ".docx":
            return Extracted(
                _docx(path),
                digest,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        raw = path.read_bytes()
    except PermissionError:
        raise ExtractFailed("permission denied") from None
    except OSError as exc:
        raise ExtractFailed(f"cannot read: {exc.strerror or exc}") from None
    if b"\x00" in raw[:4096]:
        raise Skip("looks like a binary file")
    text = raw.decode("utf-8", errors="replace")[:MAX_TEXT_CHARS]
    return Extracted(text, digest, "text/plain")


def _pdf(path: Path) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    raise ExtractFailed("the PDF is password-protected")
            except ExtractFailed:
                raise
            except Exception:
                raise ExtractFailed("the PDF is password-protected") from None
        parts = []
        for i, page in enumerate(reader.pages):
            if i >= MAX_PDF_PAGES:
                break
            parts.append(page.extract_text() or "")
    except ExtractFailed:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise ExtractFailed(f"damaged or unsupported PDF ({type(exc).__name__})") from None
    text = "\n\n".join(p.strip() for p in parts if p.strip())
    if not text:
        raise Skip("no text layer (scanned PDF; OCR arrives with Vision)")
    return text[:MAX_TEXT_CHARS]


def _docx(path: Path) -> str:
    import zipfile

    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError

    try:
        doc = Document(str(path))
    except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise ExtractFailed(f"damaged or unsupported Word file ({type(exc).__name__})") from None
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    text = "\n".join(parts)
    if not text.strip():
        raise Skip("no text")
    return text[:MAX_TEXT_CHARS]


def chunk(
    text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP
) -> list[tuple[str, int, int]]:
    """Split into ~``size``-character chunks overlapping by ``overlap``, preferring to end at a
    paragraph, line or sentence break. Returns (text, start, end) with ``text == src[start:end]``
    stripped of surrounding whitespace only."""
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    n = len(text)
    out: list[tuple[str, int, int]] = []
    start = 0
    while start < n:
        end = min(n, start + size)
        if end < n:
            window = text[start + size // 2 : end]
            for sep in ("\n\n", "\n", ". ", " "):
                cut = window.rfind(sep)
                if cut != -1:
                    end = start + size // 2 + cut + len(sep)
                    break
        piece = text[start:end]
        if piece.strip():
            out.append((piece.strip(), start, end))
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return out
