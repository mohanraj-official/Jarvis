"""Event envelope used by the in-process EventBus (docs/11 §5)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from jarvis.core.clock import utc_now


class Event(BaseModel):
    topic: str
    ts: datetime = Field(default_factory=utc_now)
    payload: dict[str, Any] = Field(default_factory=dict)
