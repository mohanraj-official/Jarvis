"""Token estimation and context budgeting (FR-BRN-008).

Before a request we only need a conservative estimate; exact counts come back from the
server (``prompt_eval_count`` / ``eval_count``) and are recorded per message.
"""

from __future__ import annotations

from jarvis.contracts.llm import ChatMessage

CHARS_PER_TOKEN = 3.5  # conservative for English/code with BPE tokenizers
MESSAGE_OVERHEAD = 4  # role markers / separators per message
IMAGE_TOKENS = 768  # rough budget per attached image for small VLMs


def estimate_tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN) + 1 if text else 0


def estimate_messages(messages: list[ChatMessage]) -> int:
    total = 0
    for m in messages:
        total += MESSAGE_OVERHEAD + estimate_tokens(m.content) + IMAGE_TOKENS * len(m.images)
    return total


def fit_history(
    system: list[ChatMessage], history: list[ChatMessage], num_ctx: int, reserve_ratio: float = 0.25
) -> tuple[list[ChatMessage], int]:
    """Keep the system messages and as many of the most recent history messages as fit in
    ``num_ctx`` while reserving ``reserve_ratio`` of the window for the answer.

    Returns (messages, number_of_history_messages_dropped).
    """
    budget = int(num_ctx * (1 - reserve_ratio)) - estimate_messages(system)
    kept: list[ChatMessage] = []
    for msg in reversed(history):
        cost = estimate_messages([msg])
        if cost > budget:
            break
        kept.append(msg)
        budget -= cost
    kept.reverse()
    return [*system, *kept], len(history) - len(kept)
