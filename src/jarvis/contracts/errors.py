"""Error model shared by all layers (docs/11 §2)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ErrorCode(StrEnum):
    VALIDATION = "E_VALIDATION"
    PERMISSION_DENIED = "E_PERMISSION_DENIED"
    USER_REJECTED = "E_USER_REJECTED"
    POLICY_VIOLATION = "E_POLICY_VIOLATION"
    NOT_FOUND = "E_NOT_FOUND"
    CONFLICT = "E_CONFLICT"
    TIMEOUT = "E_TIMEOUT"
    CANCELLED = "E_CANCELLED"
    UNAVAILABLE = "E_UNAVAILABLE"
    RESOURCE_LIMIT = "E_RESOURCE_LIMIT"
    EXTERNAL = "E_EXTERNAL"
    INTERNAL = "E_INTERNAL"


class ErrorInfo(BaseModel):
    """User-presentable, redacted error description."""

    code: ErrorCode
    message: str
    retryable: bool = False
    hint: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    trace_id: str | None = None


class JarvisError(Exception):
    """Exception carrying an :class:`ErrorInfo`. Raise this instead of bare exceptions
    whenever the failure is expected and explainable."""

    def __init__(self, info: ErrorInfo) -> None:
        super().__init__(f"{info.code}: {info.message}")
        self.info = info

    @classmethod
    def of(
        cls,
        code: ErrorCode,
        message: str,
        *,
        hint: str | None = None,
        retryable: bool = False,
        **details: Any,
    ) -> JarvisError:
        return cls(
            ErrorInfo(code=code, message=message, hint=hint, retryable=retryable, details=details)
        )

    @property
    def code(self) -> ErrorCode:
        return self.info.code
