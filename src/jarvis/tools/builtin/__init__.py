"""Built-in tools. ``builtin_tools()`` lists every tool JARVIS ships, for the registry."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.tools.base import Tool
from jarvis.tools.builtin.apps import (
    AppIndex,
    AppsClose,
    AppsFocus,
    AppsLaunch,
    AppsList,
    ProcsKill,
    ProcsList,
    SysOpenPath,
    SysOpenUrl,
)
from jarvis.tools.builtin.cmd_templates import CmdRunTemplate, Template
from jarvis.tools.builtin.elevated import (
    ElevatedServiceControl,
    ElevatedWingetInstall,
    ElevatedWingetUninstall,
)
from jarvis.tools.builtin.fs_read import FsList, FsReadText, FsSearch, FsStat
from jarvis.tools.builtin.fs_write import (
    FsCopy,
    FsCreateDir,
    FsDelete,
    FsDeletePermanent,
    FsMove,
    FsOrganize,
    FsRename,
    FsUndo,
    FsWriteText,
)
from jarvis.tools.builtin.sysinfo import SysInfo
from jarvis.tools.builtin.uia import UiaClick, UiaInspect, UiaListWindows, UiaTypeText
from jarvis.tools.limits import Limits
from jarvis.tools.undo import UndoStore


def builtin_tools(
    limits: Limits,
    is_sensitive: Callable[[Path], str | None] | None = None,
    *,
    undo: UndoStore | None = None,
    guard: Any = None,
    procs: Any = None,
    externals: Any = None,
    templates: dict[str, Template] | None = None,
    elevation: Any = None,
) -> list[Tool]:
    tools: list[Tool] = [
        FsList(limits, is_sensitive),
        FsStat(),
        FsReadText(limits),
        FsSearch(limits, is_sensitive),
        SysInfo(),
    ]
    if undo is not None and guard is not None:  # file-changing tools need both
        tools += [
            FsWriteText(),
            FsCreateDir(),
            FsCopy(limits, undo),
            FsMove(limits, undo),
            FsOrganize(limits, undo),
            FsRename(undo),
            FsDelete(limits),
            FsDeletePermanent(limits),
            FsUndo(undo, guard),
        ]
    index = AppIndex()
    tools += [
        AppsList(index), AppsLaunch(index), AppsFocus(), AppsClose(), ProcsList(), ProcsKill(),
        SysOpenPath(), SysOpenUrl(),
        UiaListWindows(), UiaInspect(), UiaClick(), UiaTypeText(),
    ]  # fmt: skip
    if procs is not None and guard is not None:
        tools.append(
            CmdRunTemplate(templates or {}, procs, guard, externals, limits.max_output_bytes)
        )
    if elevation is not None:
        tools += [
            ElevatedWingetInstall(elevation, procs),
            ElevatedWingetUninstall(elevation, procs),
            ElevatedServiceControl(elevation),
        ]
    return tools
