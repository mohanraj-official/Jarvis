"""Built-in tools. ``builtin_tools()`` lists every tool JARVIS ships, for the registry."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from jarvis.tools.base import Tool
from jarvis.tools.builtin.fs_read import FsList, FsReadText, FsStat
from jarvis.tools.builtin.sysinfo import SysInfo
from jarvis.tools.limits import Limits


def builtin_tools(
    limits: Limits, is_sensitive: Callable[[Path], str | None] | None = None
) -> list[Tool]:
    return [FsList(limits, is_sensitive), FsStat(), FsReadText(limits), SysInfo()]
