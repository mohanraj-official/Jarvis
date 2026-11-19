"""Memory, projects and documents contracts (docs/09 M08, docs/10 §3)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

MAX_TITLE = 120
MAX_CONTENT = 8 * 1024  # bytes (UTF-8), FR-MEM-001 / prompt 08 §8.1


class MemoryKind(StrEnum):
    PREFERENCE = "preference"
    INSTRUCTION = "instruction"
    FACT = "fact"
    NOTE = "note"
    PROJECT = "project"


class MemorySource(StrEnum):
    USER = "user"  # typed by the user (Memory page or "remember …" in chat)
    ASSISTANT_ACCEPTED = "assistant_accepted"  # suggested by JARVIS, accepted by the user
    IMPORTED = "imported"


KIND_LABEL = {
    MemoryKind.PREFERENCE: "Preference",
    MemoryKind.INSTRUCTION: "Instruction",
    MemoryKind.FACT: "Fact",
    MemoryKind.NOTE: "Note",
    MemoryKind.PROJECT: "Project",
}


class MemoryCreate(BaseModel):
    kind: MemoryKind = MemoryKind.FACT
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    content: str = Field(min_length=1)
    pinned: bool = False
    project_id: str | None = None

    @field_validator("title", "content")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v

    @field_validator("content")
    @classmethod
    def _size(cls, v: str) -> str:
        if len(v.encode("utf-8")) > MAX_CONTENT:
            raise ValueError(f"must be at most {MAX_CONTENT // 1024} KB")
        return v


class MemoryUpdate(BaseModel):
    kind: MemoryKind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=MAX_TITLE)
    content: str | None = None
    pinned: bool | None = None

    @field_validator("content")
    @classmethod
    def _size(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        if len(v.encode("utf-8")) > MAX_CONTENT:
            raise ValueError(f"must be at most {MAX_CONTENT // 1024} KB")
        return v


class MemoryItem(BaseModel):
    id: str
    kind: MemoryKind
    title: str
    content: str
    source: MemorySource
    pinned: bool
    project_id: str | None = None
    created_at: datetime
    updated_at: datetime
    last_used_at: datetime | None = None


class Suggestion(BaseModel):
    id: str
    kind: MemoryKind
    title: str
    content: str
    status: Literal["pending", "accepted", "rejected"]
    origin_message_id: str | None = None
    conversation_id: str | None = None
    memory_id: str | None = None
    created_at: datetime


SourceType = Literal["memory", "message", "document"]


class SearchHit(BaseModel):
    source: SourceType
    id: str  # memory id, message id or chunk id
    title: str
    snippet: str
    score: float  # higher is better
    kind: str | None = None  # memory kind
    conversation_id: str | None = None  # for messages
    path: str | None = None  # for documents
    when: datetime | None = None


class Project(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=80)
    root_path: str | None = None
    description: str | None = None
    created_at: datetime
    last_opened_at: datetime | None = None


class IndexedFolder(BaseModel):
    id: str
    path: str
    project_id: str | None = None
    status: Literal["idle", "indexing", "paused", "done", "failed"]
    checkpoint: str | None = None
    files_total: int = 0
    files_done: int = 0
    files_indexed: int = 0
    files_skipped: int = 0
    files_failed: int = 0
    error: str | None = None
    last_run_at: datetime | None = None


class DocumentRecord(BaseModel):
    id: str
    path: str
    folder_id: str | None
    size: int
    status: Literal["indexed", "failed", "skipped"]
    error: str | None = None
    chunks: int = 0
    indexed_at: datetime | None = None


class MemoryStats(BaseModel):
    memories: int
    pending_suggestions: int
    documents: int
    chunks: int
    projects: int
    database_bytes: int
