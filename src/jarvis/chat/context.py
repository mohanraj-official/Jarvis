"""Prompt assembly and context-window budgeting (FR-CHT-007, FR-BRN-008).

Order: persona (with live capability list + time) → user instructions (Phase 8) →
rolling summary of older turns (if any) → as many recent messages as fit, reserving 25 %
of the window for the answer. Attachments are re-attached to their user message as
untrusted blocks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from jarvis.brain.tokens import CHARS_PER_TOKEN, estimate_messages, fit_history
from jarvis.chat.attachments import wrap_untrusted
from jarvis.contracts.chat import MessageRecord
from jarvis.contracts.llm import ChatMessage
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus

PERSONA_FILE = Path(__file__).resolve().parent / "prompts" / "persona.md"

# What each capability lets the assistant do, phrased for the model (kept short: every
# prompt token costs ~20 ms on this CPU).
CAPABILITY_PHRASES = {
    # The Phase 5 "tools" engine exists before the assistant may call it (Phase 6), so the
    # model is told it can use tools only once the system agent is available.
    "system_agent": "use tools to open apps or files",
    "browser": "search and read the web with the JARVIS browser",
    "memory": "remember things from other conversations",
    "voice": "listen or speak",
    "vision": "see the screen or images",
    "dev_agent": "open or change code projects on disk",
    "image": "edit images",
    "media": "process audio or video",
}


@dataclass
class BuiltContext:
    messages: list[ChatMessage]
    estimated_tokens: int
    dropped: list[MessageRecord]  # history that did not fit (candidates for summarising)
    used_summary: bool


def capability_text(caps: CapabilityRegistry) -> str:
    can, cannot = [], []
    for cap_id, phrase in CAPABILITY_PHRASES.items():
        cap = caps.get(cap_id)
        if cap is not None and cap.status in (
            CapabilityStatus.AVAILABLE,
            CapabilityStatus.EXPERIMENTAL,
        ):
            can.append(phrase)
        else:
            cannot.append(phrase)
    text = (
        "In this chat you can explain, write (including long essays and code), summarise and "
        "translate from your own knowledge, and you see the whole conversation so far"
    )
    text += (", and " + ", ".join(can) + ".") if can else "."
    if cannot:
        text += " You cannot yet " + ", ".join(cannot) + "."
    unavailable = CapabilityStatus.UNAVAILABLE_HARDWARE
    hw = [
        c
        for c in ("video_generation", "music_generation")
        if (cap := caps.get(c)) is not None and cap.status is unavailable
    ]
    if hw:
        text += (
            " Generating new video or music is not possible on this computer (it needs a large "
            "dedicated GPU); say so plainly and never pretend to make it."
        )
    return text


def persona(caps: CapabilityRegistry, now: datetime) -> str:
    """Stable for a whole day (date only, at the end) so the model server can reuse its
    cached prompt prefix between turns instead of re-reading the persona every time."""
    template = PERSONA_FILE.read_text(encoding="utf-8")
    browser = caps.get("browser")
    if browser is not None and browser.usable:
        internet = (
            "Your own knowledge has no live internet access: for current information, use the "
            "web tools when they are offered."
        )
    else:
        internet = "You have no internet access."
    return template.format(
        capabilities=capability_text(caps), internet=internet, today=now.strftime("%A %d %B %Y")
    )


def to_chat_message(m: MessageRecord) -> ChatMessage:
    content = m.content
    if m.role == "user":
        texts = m.metadata.get("attachment_texts") or []
        for att, text in zip(m.attachments, texts, strict=False):
            if att.kind == "image" and not text:
                continue
            content += "\n\n" + wrap_untrusted(
                att.name, text, att.truncated, "image" if att.kind == "image" else "file"
            )
    if m.role == "assistant" and m.status == "cancelled" and content:
        content += "\n\n[answer stopped by the user]"
    actions = m.metadata.get("actions") if m.role == "assistant" else None
    if actions:
        done = "; ".join(
            f"{a['tool']} → {a['status']}"
            + (f" (undo id {a['undo_id']})" if a.get("undo_id") else "")
            for a in actions[:12]
        )
        content += f"\n[Actions taken: {done}]"
    return ChatMessage(role=m.role if m.role != "tool" else "assistant", content=content)  # type: ignore[arg-type]


def build_context(
    *,
    history: list[MessageRecord],
    caps: CapabilityRegistry,
    now: datetime,
    num_ctx: int,
    summary: str | None = None,
    summary_upto: str | None = None,
    instructions: str | None = None,
) -> BuiltContext:
    """``history`` = non-superseded messages in order, ending with the new user message.
    Messages with errors or empty content are skipped."""
    system_text = persona(caps, now)
    if instructions:  # memory section (Phase 8): its own headings and memory ids
        system_text += f"\n\n{instructions}"
    system = [ChatMessage(role="system", content=system_text)]
    usable = [
        m
        for m in history
        if m.content.strip() and m.status != "error" and m.role in ("user", "assistant")
    ]
    used_summary = False
    if summary and summary_upto:
        ids = [m.id for m in usable]
        if summary_upto in ids:
            usable = usable[ids.index(summary_upto) + 1 :]
            system.append(
                ChatMessage(
                    role="system",
                    content=f"Summary of the earlier part of this conversation:\n{summary}",
                )
            )
            used_summary = True
    chat_history = [to_chat_message(m) for m in usable]
    messages, dropped_count = fit_history(system, chat_history, num_ctx)
    if chat_history and dropped_count == len(chat_history):
        # The newest message alone is larger than the window: keep it, truncated, so the
        # model always sees the user's actual question.
        budget_tokens = int(num_ctx * 0.75) - estimate_messages(system) - 16
        last = chat_history[-1]
        keep_chars = max(200, int(budget_tokens * CHARS_PER_TOKEN))
        trimmed = last.model_copy(
            update={"content": last.content[:keep_chars] + "\n[…truncated to fit]"}
        )
        messages = [*system, trimmed]
        dropped_count = len(chat_history) - 1
    return BuiltContext(
        messages=messages,
        estimated_tokens=estimate_messages(messages),
        dropped=usable[:dropped_count],
        used_summary=used_summary,
    )
