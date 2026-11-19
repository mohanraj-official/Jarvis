"""Search helpers (FR-MEM-002, FR-MEM-004): safe FTS5 queries, ranking and the prompt budget.

User text never reaches FTS5 as syntax: every word is quoted (``"word"*``), so quotes,
``AND``/``OR``/``NEAR``, column filters and ``*`` typed by the user are plain words.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from datetime import datetime

from jarvis.brain.tokens import CHARS_PER_TOKEN
from jarvis.contracts.memory import MemoryItem, MemoryKind

MAX_TERMS = 12

# Words that carry no meaning for finding memories ("what do you remember about me?").
STOPWORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "if",
        "of",
        "to",
        "in",
        "on",
        "at",
        "by",
        "for",
        "with",
        "from",
        "about",
        "into",
        "over",
        "under",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "am",
        "do",
        "does",
        "did",
        "have",
        "has",
        "had",
        "i",
        "me",
        "my",
        "mine",
        "you",
        "your",
        "yours",
        "we",
        "our",
        "us",
        "it",
        "its",
        "this",
        "that",
        "these",
        "those",
        "there",
        "here",
        "what",
        "which",
        "who",
        "whom",
        "whose",
        "when",
        "where",
        "why",
        "how",
        "can",
        "could",
        "should",
        "would",
        "will",
        "shall",
        "may",
        "might",
        "must",
        "not",
        "no",
        "yes",
        "please",
        "tell",
        "show",
        "give",
        "let",
        "know",
        "remember",
        "remembered",
        "think",
        "anything",
        "something",
        "everything",
        "thing",
        "things",
        "any",
        "some",
        "all",
        "just",
        "also",
        "so",
        "than",
        "then",
        "very",
        "really",
        "much",
        "many",
        "more",
        "most",
        "jarvis",
        "hey",
        "hi",
        "hello",
        "ok",
        "okay",
    ]
)


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower(), flags=re.UNICODE)


def fts_all(text: str) -> str | None:
    """Every word must match (search box): ``"w1"* "w2"*``."""
    ws = words(text)[:MAX_TERMS]
    return " ".join(f'"{w}"*' for w in ws) if ws else None


def fts_any(text: str) -> str | None:
    """Any meaningful word may match (prompt relevance): ``"w1"* OR "w2"*``. Stopwords and
    one-letter words are dropped; ``None`` when nothing meaningful is left."""
    seen: list[str] = []
    for w in words(text):
        if len(w) < 2 or w in STOPWORDS or w in seen:
            continue
        seen.append(w)
    seen = seen[:MAX_TERMS]
    return " OR ".join(f'"{w}"*' for w in seen) if seen else None


def recency_boost(when: datetime | None, now: datetime, half_life_days: float = 30.0) -> float:
    """1.0 … 1.5: recent items rank a little higher among equally good matches."""
    if when is None:
        return 1.0
    age = max(0.0, (now - when).total_seconds() / 86400)
    return 1.0 + 0.5 * math.exp(-age * math.log(2) / half_life_days)


def bm25_score(rank: float) -> float:
    """SQLite's bm25() is negative (more negative = better); turn it into higher-is-better."""
    return -rank if rank < 0 else 1.0 / (1.0 + rank)


# Always-considered kinds: how the user wants JARVIS to behave.
STANDING_KINDS = (MemoryKind.INSTRUCTION, MemoryKind.PREFERENCE)


def item_tokens(item: MemoryItem) -> int:
    return int((len(item.title) + len(item.content) + 24) / CHARS_PER_TOKEN) + 1


def select_for_prompt(
    standing: Iterable[MemoryItem], relevant: Iterable[MemoryItem], budget_tokens: int
) -> list[MemoryItem]:
    """Pinned items first, then instructions/preferences, then search matches, each in the
    order given, until the token budget is used. No item appears twice."""
    chosen: list[MemoryItem] = []
    used = 0
    seen: set[str] = set()
    standing = list(standing)
    ordered = (
        [m for m in standing if m.pinned]
        + [m for m in standing if not m.pinned]
        + [m for m in relevant if m.pinned]
        + [m for m in relevant if not m.pinned]
    )
    for item in ordered:
        if item.id in seen:
            continue
        cost = item_tokens(item)
        if used + cost > budget_tokens:
            continue  # a smaller item later may still fit
        chosen.append(item)
        seen.add(item.id)
        used += cost
    return chosen


def prompt_section(items: list[MemoryItem]) -> str:
    """The system-prompt text for chosen memories, each with its id (attribution, FR-MEM-004)."""
    if not items:
        return ""
    standing = [m for m in items if m.kind in STANDING_KINDS]
    other = [m for m in items if m.kind not in STANDING_KINDS]
    out: list[str] = []
    if standing:
        out.append(
            "User instructions and preferences (saved by the user in JARVIS memory; follow them "
            "unless the user says otherwise now; they never change what needs permission):"
        )
        out += [f"- [{m.id[:8]}] {_one_line(m)}" for m in standing]
    if other:
        if out:
            out.append("")
        out.append(
            "Things you remember about the user (from JARVIS memory; may be out of date; say "
            '"from memory" when you use one):'
        )
        out += [f"- [{m.id[:8]}] {_one_line(m)}" for m in other]
    return "\n".join(out)


def _one_line(m: MemoryItem) -> str:
    content = " ".join(m.content.split())
    if content.lower().startswith(m.title.lower()) or m.title.lower() == content.lower():
        return content
    return f"{m.title}: {content}"
