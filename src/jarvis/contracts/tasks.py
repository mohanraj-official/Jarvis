"""Task contracts (docs/14_TASK_EXECUTION_DESIGN.md §1–2)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from jarvis.contracts.errors import ErrorInfo

ResourceClass = Literal["io", "cpu_heavy", "llm", "browser", "elevated"]


class TaskState(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    PAUSED = "paused"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    INTERRUPTED = "interrupted"


TERMINAL_STATES: frozenset[TaskState] = frozenset(
    {
        TaskState.CANCELLED,
        TaskState.SUCCEEDED,
        TaskState.FAILED,
        TaskState.TIMED_OUT,
        TaskState.INTERRUPTED,
    }
)
ACTIVE_STATES: frozenset[TaskState] = frozenset(set(TaskState) - TERMINAL_STATES)


class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    resource_class: ResourceClass = "io"
    priority: int = Field(default=50, ge=0, le=100)
    timeout_s: float | None = Field(default=None, gt=0)
    resumable: bool = False
    pausable: bool = False
    parent_id: str | None = None
    requested_by: str = "user"
    notify: Literal["never", "on_failure", "always"] = "on_failure"
    input: dict[str, Any] = Field(default_factory=dict)


class TaskSnapshot(BaseModel):
    """Immutable view of a task's current state, published on the event bus."""

    id: str
    kind: str
    title: str
    status: TaskState
    resource_class: ResourceClass
    priority: int
    progress: float | None = None
    progress_message: str | None = None
    requested_by: str
    parent_id: str | None = None
    input: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None
    error: ErrorInfo | None = None
    resumable: bool = False
    pausable: bool = False
    timeout_s: float | None = None
    attempt: int = 1
    notify: Literal["never", "on_failure", "always"] = "on_failure"
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATES
