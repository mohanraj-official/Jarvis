"""Subtitles (FR-MED-006): SRT and WebVTT from timestamped transcript segments.

Rules (common broadcast guidance): at most 2 lines of at most 42 characters per cue, cues
between about 1 and 7 seconds; long segments are split at word boundaries and their time is
shared in proportion to the text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHARS = 42
MAX_LINES = 2
MIN_CUE_S = 0.8
MAX_CUE_S = 7.0


@dataclass
class Cue:
    start: float
    end: float
    text: str  # may contain one "\n"


def _clock(seconds: float, sep: str) -> str:
    ms = max(0, round(seconds * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def srt_time(seconds: float) -> str:
    return _clock(seconds, ",")


def vtt_time(seconds: float) -> str:
    return _clock(seconds, ".")


def wrap_lines(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    """Greedy word wrap; a single word longer than the limit is hard-split."""
    lines: list[str] = []
    cur = ""
    for word in text.split():
        while len(word) > max_chars:
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:max_chars])
            word = word[max_chars:]
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= max_chars:
            cur += " " + word
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _balance(lines: list[str]) -> str:
    """Two lines of similar length read better than a full line and a stub."""
    if len(lines) != 2:
        return "\n".join(lines)
    words = " ".join(lines).split()
    best = lines
    best_diff = abs(len(lines[0]) - len(lines[1]))
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if len(a) <= MAX_CHARS and len(b) <= MAX_CHARS and abs(len(a) - len(b)) < best_diff:
            best, best_diff = [a, b], abs(len(a) - len(b))
    return "\n".join(best)


def split_segment(start: float, end: float, text: str) -> list[Cue]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    lines = wrap_lines(text)
    blocks = [lines[i : i + MAX_LINES] for i in range(0, len(lines), MAX_LINES)]
    dur = max(end - start, 0.0)
    # also split blocks that would stay on screen too long
    if dur / len(blocks) > MAX_CUE_S and len(lines) > 1:
        blocks = [[ln] for ln in lines]
    total = sum(len(" ".join(b)) for b in blocks) or 1
    cues, t = [], start
    for b in blocks:
        share = dur * len(" ".join(b)) / total
        cues.append(Cue(t, t + share, _balance(b)))
        t += share
    return cues


def build_cues(segments: list[dict]) -> list[Cue]:
    """``segments``: ``[{"start", "end", "text"}]`` in seconds (absolute)."""
    cues: list[Cue] = []
    for seg in sorted(segments, key=lambda s: float(s["start"])):
        cues += split_segment(float(seg["start"]), float(seg["end"]), str(seg.get("text", "")))
    # no overlaps; give very short cues a minimum on-screen time where there is room
    for i, c in enumerate(cues):
        nxt = cues[i + 1].start if i + 1 < len(cues) else None
        if c.end - c.start < MIN_CUE_S:
            c.end = c.start + MIN_CUE_S
        if nxt is not None and c.end > nxt:
            c.end = max(nxt, c.start + 0.05)
    return cues


def to_srt(cues: list[Cue]) -> str:
    out = []
    for i, c in enumerate(cues, 1):
        out.append(f"{i}\n{srt_time(c.start)} --> {srt_time(c.end)}\n{c.text}\n")
    return "\n".join(out)


def to_vtt(cues: list[Cue]) -> str:
    body = "\n".join(f"{vtt_time(c.start)} --> {vtt_time(c.end)}\n{c.text}\n" for c in cues)
    return "WEBVTT\n\n" + body


_SRT_BLOCK = re.compile(
    r"(\d+)\s*\n(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})\s*\n(.+?)(?:\n\s*\n|\Z)",
    re.S,
)


def _secs(stamp: str) -> float:
    h, m, rest = stamp.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def parse_srt(text: str) -> list[Cue]:
    return [
        Cue(_secs(a), _secs(b), body.strip())
        for _n, a, b, body in _SRT_BLOCK.findall(text.replace("\r\n", "\n"))
    ]


def validate(cues: list[Cue]) -> list[str]:
    """Problems with a cue list (empty when it follows the rules)."""
    problems = []
    prev_end = 0.0
    for i, c in enumerate(cues, 1):
        lines = c.text.split("\n")
        if len(lines) > MAX_LINES:
            problems.append(f"cue {i}: {len(lines)} lines")
        if any(len(ln) > MAX_CHARS for ln in lines):
            problems.append(f"cue {i}: line longer than {MAX_CHARS}")
        if c.end <= c.start:
            problems.append(f"cue {i}: ends before it starts")
        if c.start < prev_end - 1e-6:
            problems.append(f"cue {i}: overlaps the previous cue")
        prev_end = c.end
    return problems


def transcript_lines(segments: list[dict]) -> list[str]:
    """``[mm:ss] text`` lines (``[h:mm:ss]`` past an hour) for transcripts and summaries."""
    out = []
    for s in segments:
        t = int(float(s["start"]))
        stamp = (
            f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"
            if t >= 3600
            else f"{t // 60:02d}:{t % 60:02d}"
        )
        text = str(s.get("text", "")).strip()
        if text:
            out.append(f"[{stamp}] {text}")
    return out
