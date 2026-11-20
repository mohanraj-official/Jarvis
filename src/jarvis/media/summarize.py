"""Summaries of audio/video through their transcripts (FR-MED-007): map-reduce.

Map: each chunk of ``[mm:ss] text`` lines → short bullet notes that keep timestamps.
Reduce: all notes → Markdown (summary, key points with timestamps, decisions/actions).
A single short transcript skips the map step.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable

CHUNK_CHARS = 6000
MAX_NOTES_CHARS = 12000

MAP_PROMPT = (
    "You take notes on one part of a recording's transcript. Write 3 to 8 short bullet points "
    "covering what is said in this part. Start each bullet with the [mm:ss] timestamp where that "
    "point starts, copied from the transcript. Only use what the transcript says; do not add "
    "facts. The transcript comes from automatic speech recognition and may contain mistakes."
)
REDUCE_PROMPT = (
    "Write a summary of a recording from the notes or transcript below, in Markdown, with exactly "
    "these sections:\n"
    "## Summary\n3 to 6 sentences.\n"
    "## Key points\nBullets, each starting with its [mm:ss] timestamp copied from the input.\n"
    "## Decisions and action items\nBullets for decisions, reminders and anything someone "
    "is asked or advised to do; write 'None mentioned.' only if there are none.\n"
    "Only use what the input says. Do not invent names, numbers or timestamps."
)

Ask = Callable[[str, str, int], Awaitable[str]]  # (system, user, max tokens) → text
_BAD_STAMP = re.compile(r"\[(\d{1,2})[-.](\d{2})\]")


def fix_stamps(text: str) -> str:
    """Small models sometimes write ``[00-08]`` or ``[00.08]``; restore ``[00:08]``."""
    return _BAD_STAMP.sub(lambda m: f"[{m.group(1)}:{m.group(2)}]", text)


def chunk_lines(lines: list[str], max_chars: int = CHUNK_CHARS) -> list[list[str]]:
    chunks: list[list[str]] = []
    cur: list[str] = []
    size = 0
    for line in lines:
        line = line[:max_chars]
        if cur and size + len(line) + 1 > max_chars:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        chunks.append(cur)
    return chunks


async def summarize(lines: list[str], ask: Ask, progress: Callable[[float | None, str], None] | None = None,
                    title: str = "") -> str:  # fmt: skip
    """Markdown summary of transcript ``lines`` (``[mm:ss] text``)."""
    prog = progress or (lambda f, m: None)
    if not lines:
        return "## Summary\nNo speech was recognised in this recording.\n"
    chunks = chunk_lines(lines)
    if len(chunks) == 1:
        prog(0.5, "Summarising")
        user = f"Recording: {title}\n\nTranscript:\n" + "\n".join(chunks[0])
        return fix_stamps((await ask(REDUCE_PROMPT, user, 700)).strip())
    notes: list[str] = []
    for i, ch in enumerate(chunks):
        prog(i / (len(chunks) + 1), f"Reading part {i + 1} of {len(chunks)}")
        notes.append((await ask(MAP_PROMPT, "\n".join(ch), 350)).strip())
    joined = "\n".join(notes)
    # very long recordings: reduce the notes again until they fit one request
    for _ in range(3):
        if len(joined) <= MAX_NOTES_CHARS:
            break
        groups = chunk_lines(joined.splitlines(), MAX_NOTES_CHARS // 2)
        notes = [(await ask(MAP_PROMPT, "\n".join(g), 350)).strip() for g in groups]
        joined = "\n".join(notes)
    joined = joined[:MAX_NOTES_CHARS]
    prog(len(chunks) / (len(chunks) + 1), "Writing the summary")
    return fix_stamps(
        (await ask(REDUCE_PROMPT, f"Recording: {title}\n\nNotes:\n{joined}", 800)).strip()
    )
