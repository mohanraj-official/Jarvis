"""Resource limits applied to every tool (FR-SEC-014, docs/12 §9) and output truncation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from jarvis.core.config import SecuritySettings


@dataclass(frozen=True)
class Limits:
    max_read_bytes: int = 1_000_000
    max_batch_files: int = 500
    max_output_bytes: int = 64_000
    default_timeout_s: float = 30.0

    @classmethod
    def from_settings(cls, s: SecuritySettings) -> Limits:
        return cls(
            max_read_bytes=int(s.max_read_mb * 1_000_000),
            max_batch_files=s.max_batch_files,
            max_output_bytes=s.max_output_kb * 1000,
            default_timeout_s=s.default_timeout_s,
        )


def json_size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8"))


def truncate_output(value: dict[str, Any], max_bytes: int) -> tuple[dict[str, Any], bool]:
    """Shrink the longest strings and lists until the JSON fits in ``max_bytes``.

    Returns the (possibly) shortened copy and whether anything was cut. Strings get a visible
    "[… truncated]" marker so the model knows the content is incomplete.
    """
    if json_size(value) <= max_bytes:
        return value, False
    data = json.loads(json.dumps(value, ensure_ascii=False, default=str))
    marker = " [… truncated]"
    for _ in range(200):
        size = json_size(data)
        if size <= max_bytes:
            break
        excess = size - max_bytes
        target = _largest(data)
        if target is None:
            break
        parent, key, item = target
        if isinstance(item, str):
            keep = max(0, len(item) - excess - len(marker) - 16)
            parent[key] = item[:keep] + marker
        else:  # list
            parent[key] = item[: max(0, len(item) // 2)]
    return data, True


def _largest(node: Any, parent: Any = None, key: Any = None, best: Any = None) -> Any:
    if isinstance(node, dict):
        for k, v in node.items():
            best = _largest(v, node, k, best)
    elif isinstance(node, list):
        if parent is not None and len(node) > 1:
            size = json_size(node)
            if best is None or size > best[3]:
                best = (parent, key, node, size)
        for i, v in enumerate(node):
            best = _largest(v, node, i, best)
    elif isinstance(node, str) and parent is not None and len(node) > 32:
        size = len(node.encode("utf-8"))
        if best is None or size > best[3]:
            best = (parent, key, node, size)
    return best[:3] if best is not None and parent is None else best
