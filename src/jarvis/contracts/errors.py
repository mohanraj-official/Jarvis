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


def os_error_info(exc: OSError) -> ErrorInfo:
    """A failure from Windows itself (disk full, access refused, file vanished) as a message a
    person can act on, instead of "Unexpected error: OSError" logged as a JARVIS crash
    (Phase 17 fault injection, NFR-USE-003)."""
    import errno

    where = f" ({exc.filename})" if getattr(exc, "filename", None) else ""
    winerror = getattr(exc, "winerror", None)
    if exc.errno == errno.ENOSPC or winerror in (39, 112):  # ERROR_HANDLE_DISK_FULL / DISK_FULL
        return ErrorInfo(
            code=ErrorCode.RESOURCE_LIMIT,
            message=f"The disk is full{where}.",
            hint="Free some space (empty the Recycle Bin, move large files), then try again.",
            retryable=True,
        )
    if isinstance(exc, PermissionError):
        return ErrorInfo(
            code=ErrorCode.PERMISSION_DENIED,
            message=f"Windows refused access{where}.",
            hint="The file may be open in another program or read-only. Close it, then retry.",
            retryable=True,
        )
    if isinstance(exc, FileNotFoundError):
        return ErrorInfo(
            code=ErrorCode.NOT_FOUND, message=f"The file or folder no longer exists{where}."
        )
    reason = exc.strerror or type(exc).__name__
    return ErrorInfo(
        code=ErrorCode.EXTERNAL,
        message=f"Windows reported an error: {reason}{where}.",
        retryable=True,
    )
