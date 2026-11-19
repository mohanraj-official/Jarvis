"""What the user asks JARVIS to remember, and how a memory is classified (FR-MEM-001/003).

Deterministic on purpose: an explicit "remember …" from the user is saved without asking the
model (user-originated, prompt 08 §8.2) and shown in chat with Edit and Forget. Anything the
*assistant* proposes goes through a suggestion the user accepts or rejects.
"""

from __future__ import annotations

import re

from jarvis.contracts.memory import MAX_TITLE, MemoryKind

# "remember that …", "please remember: …", "note that …", "keep in mind …", "don't forget …"
_REMEMBER = re.compile(
    r"^\s*(?:(?:hey|ok|okay)\s+jarvis[\s,:]*)?(?:please\s+)?(?:can you\s+|could you\s+)?"
    r"(?:remember|note|keep in mind|don'?t forget|make a note)\b"
    r"(?:\s+(?:that|this))?\s*[:,\-–]?\s*(?P<what>.+?)\s*[.!]?\s*$",
    re.I | re.S,
)
_QUESTIONISH = re.compile(r"\?\s*$")
_INSTRUCTION = re.compile(
    r"^(?:to\s+)?(?:always|never|don'?t|do not|please|call me|address me|use|reply|answer|"
    r"respond|write|speak|keep|avoid|when(?:ever)? i|if i)\b",
    re.I,
)
_PREFERENCE = re.compile(
    r"\b(?:prefer|preferred|like|likes|love|loves|hate|hates|dislike|dislikes|favou?rite|"
    r"rather|enjoy|enjoys)\b",
    re.I,
)
_ABOUT_MEMORY = re.compile(
    r"\bwhat (?:do|did) you (?:remember|know|recall)\b|\bwhat(?:'s| is) in (?:your )?memory\b|"
    r"\b(?:show|list|tell me)(?: me)? (?:my |your )?(?:memories|what you remember)\b|"
    r"\bwhat have you (?:remembered|saved|stored)\b",
    re.I,
)


def remember_request(text: str) -> str | None:
    """The thing to remember if ``text`` is an explicit request, else ``None``."""
    if _QUESTIONISH.search(text) or len(text) > 2000:
        return None  # "Do you remember …?" / "Remember when …?" are questions
    m = _REMEMBER.match(text)
    if not m:
        return None
    what = m.group("what").strip().strip("\"'“”").strip()
    if len(what) < 3:
        return None
    return what[0].upper() + what[1:]


def asks_about_memory(text: str) -> bool:
    return bool(_ABOUT_MEMORY.search(text))


def classify(content: str) -> MemoryKind:
    if _INSTRUCTION.match(content.strip()):
        return MemoryKind.INSTRUCTION
    if _PREFERENCE.search(content):
        return MemoryKind.PREFERENCE
    return MemoryKind.FACT


def make_title(content: str) -> str:
    """A short title: the first sentence or ~10 words."""
    first = re.split(r"(?<=[.!?])\s|\n", content.strip(), maxsplit=1)[0]
    words = first.split()
    title = " ".join(words[:10]) + ("…" if len(words) > 10 else "")
    title = title.rstrip(".") or content[:40]
    return title[:MAX_TITLE]
