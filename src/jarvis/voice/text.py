"""Text helpers for speech output: make an answer speakable and split it into sentences."""

from __future__ import annotations

import re

TAMIL = re.compile(r"[஀-௿]")
_CODE_BLOCK = re.compile(r"```.*?(```|$)", re.S)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_LINK = re.compile(r"\[([^\]]+)\]\((?:[^)]+)\)")
_URL = re.compile(r"https?://\S+")
_MARKUP = re.compile(r"(\*\*|__|\*|_|~~|^#{1,6}\s*|^>\s?|^\s*[-*+]\s+|^\s*\d+[.)]\s+)", re.M)
_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+(?=[\"'“(]?[A-Z0-9஀-௿])|\n{1,}")
ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "Mr.", "Mrs.", "Dr.", "vs.", "No.")


def speakable(markdown: str) -> str:
    """Markdown answer → plain text worth reading aloud (code and links are not read)."""
    text = _CODE_BLOCK.sub(" I've put the code in the chat. ", markdown)
    text = _LINK.sub(r"\1", text)
    text = _URL.sub("the link in the chat", text)
    text = _INLINE_CODE.sub(r"\1", text)
    text = _MARKUP.sub("", text)
    text = text.replace("|", ", ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def split_sentences(text: str, max_chars: int = 300) -> list[str]:
    """Sentences (or lines) for streaming speech; very long ones are split at commas/spaces."""
    protected = text
    for i, abbr in enumerate(ABBREVIATIONS):
        protected = protected.replace(abbr, f"\x00{i}\x00")
    out: list[str] = []
    for part in _SENTENCE_END.split(protected):
        part = part.strip()
        if not part:
            continue
        for i, abbr in enumerate(ABBREVIATIONS):
            part = part.replace(f"\x00{i}\x00", abbr)
        while len(part) > max_chars:
            cut = part.rfind(", ", 0, max_chars)
            cut = cut if cut > max_chars // 3 else part.rfind(" ", 0, max_chars)
            cut = cut if cut > 0 else max_chars
            out.append(part[: cut + 1].strip())
            part = part[cut + 1 :].strip()
        if part:
            out.append(part)
    return out


def is_tamil(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    return sum(1 for c in letters if TAMIL.match(c)) / len(letters) > 0.3
