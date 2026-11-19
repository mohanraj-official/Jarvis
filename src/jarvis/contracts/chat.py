"""Chat contracts (docs/09 M04). Shared by the ConversationService and the UI."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

MessageStatus = Literal["streaming", "complete", "cancelled", "error"]


class Conversation(BaseModel):
    id: str
    title: str
    title_auto: bool = True
    created_at: datetime
    updated_at: datetime
    archived: bool = False
    profile: str = "balanced"
    summary: str | None = None
    summary_upto: str | None = None


class ConversationSummary(BaseModel):
    id: str
    title: str
    updated_at: datetime
    archived: bool = False
    snippet: str = ""  # search hit excerpt, if any


class Attachment(BaseModel):
    name: str
    kind: Literal["text", "pdf", "image"]
    chars: int
    truncated: bool = False
    pages: int | None = None
    note: str | None = None  # e.g. "PDF has no text layer"
    path: str | None = None  # images: the user's file, described by the vision model


class MessageRecord(BaseModel):
    id: str
    conversation_id: str
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    status: MessageStatus = "complete"
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    created_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def attachments(self) -> list[Attachment]:
        return [Attachment.model_validate(a) for a in self.metadata.get("attachments", [])]


class TurnStarted(BaseModel):
    conversation_id: str
    user_message_id: str | None
    assistant_message_id: str
    task_id: str


class TokenDelta(BaseModel):
    """Batched streaming update published as ``chat.token``."""

    conversation_id: str
    message_id: str
    delta: str
    content_length: int


class PromptView(BaseModel):
    """Exactly what was sent to the model for the last turn (FR-CHT-007 transparency)."""

    tools: list[str] = []  # tools offered in this turn (empty = plain chat)
    memory_ids: list[str] = []  # memories placed in the prompt (FR-MEM-004 attribution)

    conversation_id: str
    model: str | None
    messages: list[dict[str, Any]]
    estimated_tokens: int
    num_ctx: int
    dropped_messages: int
    used_summary: bool
