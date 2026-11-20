"""Apps, processes and opening things (FR-SYS-001/002/003/012).

- apps.list / apps.launch use Windows' own app list (``shell:AppsFolder``, what the Start menu
  shows) and launch an entry by its AppUserModelID. Never a free-form command line.
- Apps and documents are started with ``ShellExecuteW`` like a double-click, *not* through
  ProcessSupervisor: supervised processes live in JARVIS's kill-on-close Job Object, and the
  user's apps must keep running when JARVIS closes. A static test keeps ShellExecute confined
  to this module.
- apps.close asks windows to close (WM_CLOSE) and waits; it never forces. procs.kill is a
  separate destructive tool that always shows what will be killed and refuses system,
  other-user and JARVIS's own processes.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import psutil
from pydantic import BaseModel, Field, field_validator

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import (
    ActionPreview,
    ExecutionContext,
    PermissionLevel,
    PreviewItem,
    RiskFlag,
    StrictModel,
    ToolSpec,
    TrustLevel,
)
from jarvis.core.winprocs import system_processes
from jarvis.tools.base import Tool
from jarvis.tools.builtin.winshell import in_com_thread

PROCESS_NAME = re.compile(r"^[\w .()+-]{1,80}\.exe$", re.I)
PROGRAM_EXTENSIONS = {
    ".exe",
    ".bat",
    ".cmd",
    ".ps1",
    ".vbs",
    ".vbe",
    ".js",
    ".jse",
    ".wsf",
    ".msi",
    ".msp",
    ".lnk",
    ".scr",
    ".com",
    ".pif",
    ".hta",
    ".cpl",
    ".reg",
}
PROTECTED_PROCESSES = {
    "system",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "lsaiso.exe",
    "svchost.exe",
    "fontdrvhost.exe",
    "dwm.exe",
    "memcompression",
    "secure system",
    "spoolsv.exe",
    "audiodg.exe",
    "sihost.exe",
    "ctfmon.exe",
    "msmpeng.exe",
}


def _shell_execute(target: str, verb: str = "open") -> None:
    import win32api

    try:
        win32api.ShellExecute(0, verb, target, None, None, 1)
    except Exception as exc:  # pywintypes.error
        raise JarvisError.of(
            ErrorCode.EXTERNAL, f"Windows could not open {target}: {exc}"
        ) from None


# -- app index -------------------------------------------------------------------------------
class App(BaseModel):
    name: str
    app_id: str  # AppUserModelID (or shell path) from shell:AppsFolder


def _read_apps() -> list[App]:
    import win32com.client

    shell = win32com.client.Dispatch("Shell.Application")
    folder = shell.NameSpace("shell:AppsFolder")
    apps = [App(name=str(i.Name), app_id=str(i.Path)) for i in folder.Items()]
    return sorted(
        {a.name.casefold(): a for a in apps if a.name and a.app_id}.values(),
        key=lambda a: a.name.casefold(),
    )


class AppIndex:
    """Cached list of installed apps (refreshed at most every 10 minutes)."""

    TTL_S = 600

    def __init__(self) -> None:
        self._apps: list[App] = []
        self._at = 0.0
        self._lock = asyncio.Lock()

    async def apps(self, *, refresh: bool = False) -> list[App]:
        async with self._lock:
            if refresh or not self._apps or time.monotonic() - self._at > self.TTL_S:
                self._apps = await in_com_thread(_read_apps)
                self._at = time.monotonic()
            return self._apps

    async def find(self, name: str) -> list[App]:
        """Exact name first, then names starting with it, then names containing it."""
        q = name.casefold().strip()
        apps = await self.apps()
        for test in (
            lambda a: a.name.casefold() == q,
            lambda a: a.name.casefold().startswith(q),
            lambda a: q in a.name.casefold(),
        ):
            hits = [a for a in apps if test(a)]
            if hits:
                return hits
        return []


class ListAppsArgs(StrictModel):
    query: str | None = Field(default=None, max_length=80)
    limit: int = Field(default=50, ge=1, le=300)


class ListAppsResult(BaseModel):
    apps: list[App]
    total: int


class AppsList(Tool):
    spec = ToolSpec(
        name="apps.list",
        title="List installed apps",
        description="List apps installed for this user (as in the Start menu), optionally "
        "filtered by name. Use the exact name with apps.launch.",
        input_model=ListAppsArgs,
        output_model=ListAppsResult,
        level=PermissionLevel.READ,
        timeout_s=20,
        output_trust=TrustLevel.UNTRUSTED,  # names come from outside (Phase 16)
    )

    def __init__(self, index: AppIndex) -> None:
        self.index = index

    async def run(self, args: ListAppsArgs, ctx: ExecutionContext) -> ListAppsResult:
        apps = await (self.index.find(args.query) if args.query else self.index.apps())
        return ListAppsResult(apps=apps[: args.limit], total=len(apps))


class LaunchArgs(StrictModel):
    name: str = Field(min_length=1, max_length=80, description="App name as listed by apps.list")


class LaunchResult(BaseModel):
    launched: str
    app_id: str


class AppsLaunch(Tool):
    spec = ToolSpec(
        name="apps.launch",
        title="Open an app",
        description="Start an installed app by its name (from apps.list). No command-line "
        "arguments. 'Always allow' can be granted per app.",
        input_model=LaunchArgs,
        output_model=LaunchResult,
        level=PermissionLevel.NORMAL,
        timeout_s=20,
        scope_arg="name",
    )

    def __init__(self, index: AppIndex) -> None:
        self.index = index

    async def run(self, args: LaunchArgs, ctx: ExecutionContext) -> LaunchResult:
        hits = await self.index.find(args.name)
        if not hits:
            raise JarvisError.of(
                ErrorCode.NOT_FOUND,
                f"No installed app called “{args.name}”.",
                hint="apps.list shows the exact names.",
            )
        exact = [a for a in hits if a.name.casefold() == args.name.casefold()]
        if not exact and len(hits) > 1:
            names = ", ".join(a.name for a in hits[:6])
            raise JarvisError.of(
                ErrorCode.CONFLICT,
                f"“{args.name}” matches several apps: {names}.",
                hint="Use the exact name.",
            )
        app = (exact or hits)[0]
        await asyncio.to_thread(_shell_execute, f"shell:AppsFolder\\{app.app_id}")
        return LaunchResult(launched=app.name, app_id=app.app_id)


# -- windows & closing --------------------------------------------------------------------------
def _windows_of(pids: set[int]) -> list[int]:
    import win32gui
    import win32process

    found: list[int] = []

    def cb(hwnd: int, _arg: object) -> bool:
        if (
            win32gui.IsWindowVisible(hwnd)
            and win32gui.GetWindowText(hwnd)
            and win32process.GetWindowThreadProcessId(hwnd)[1] in pids
        ):
            found.append(hwnd)
        return True

    win32gui.EnumWindows(cb, None)
    return found


def process_snapshot(attrs: list[str]) -> list[tuple[psutil.Process, dict]]:
    """Every running process with its own copy of ``attrs`` (None where access is denied).

    Not ``process_iter(attrs)`` + ``p.info``: psutil caches one Process object per pid and
    rewrites its shared ``info`` dict on every listing, so two listings running at the same
    time (a tool and the System Monitor) could read each other's attributes (KeyError found
    by the Phase 17 soak test)."""
    rows = []
    for p in psutil.process_iter():
        try:
            rows.append((p, p.as_dict(attrs, ad_value=None)))
        except psutil.Error:  # ended while we were looking
            continue
    return rows


def _user_processes(name: str) -> list[psutil.Process]:
    me = psutil.Process().username()
    return [
        p
        for p, info in process_snapshot(["name", "username"])
        if (info["name"] or "").casefold() == name.casefold() and info["username"] == me
    ]


class CloseArgs(StrictModel):
    process_name: str = Field(description="Executable name, e.g. notepad.exe (see procs.list)")

    @field_validator("process_name")
    @classmethod
    def _exe(cls, v: str) -> str:
        if not PROCESS_NAME.match(v):
            raise ValueError("use the program's file name, like notepad.exe")
        return v


class CloseResult(BaseModel):
    process_name: str
    windows_asked: int
    still_running: int


def _close_sync(name: str, wait_s: float) -> CloseResult:
    import win32con
    import win32gui

    procs = _user_processes(name)
    if not procs:
        raise JarvisError.of(ErrorCode.NOT_FOUND, f"{name} is not running.")
    hwnds = _windows_of({p.pid for p in procs})
    for h in hwnds:
        win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
    _gone, alive = psutil.wait_procs(procs, timeout=wait_s)
    return CloseResult(process_name=name, windows_asked=len(hwnds), still_running=len(alive))


class AppsClose(Tool):
    spec = ToolSpec(
        name="apps.close",
        title="Close an app",
        description="Ask an app's windows to close (like clicking X) and wait up to 5 s. The app "
        "may ask to save; nothing is forced (use procs.kill for that).",
        input_model=CloseArgs,
        output_model=CloseResult,
        level=PermissionLevel.NORMAL,
        timeout_s=15,
        scope_arg="process_name",
    )

    async def run(self, args: CloseArgs, ctx: ExecutionContext) -> CloseResult:
        return await asyncio.to_thread(_close_sync, args.process_name, 5.0)


class FocusArgs(StrictModel):
    title_contains: str = Field(min_length=2, max_length=80, description="Part of the window title")


class FocusResult(BaseModel):
    title: str


def _focus_sync(fragment: str) -> str:
    import win32con
    import win32gui

    matches: list[tuple[int, str]] = []

    def cb(hwnd: int, _arg: object) -> bool:
        title = win32gui.GetWindowText(hwnd)
        if win32gui.IsWindowVisible(hwnd) and fragment.casefold() in title.casefold():
            matches.append((hwnd, title))
        return True

    win32gui.EnumWindows(cb, None)
    if not matches:
        raise JarvisError.of(ErrorCode.NOT_FOUND, f"No open window title contains “{fragment}”.")
    hwnd, title = matches[0]
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        raise JarvisError.of(
            ErrorCode.EXTERNAL,
            "Windows did not allow bringing that window to the front.",
            hint="Windows blocks this while you are typing in another app.",
        ) from None
    return title


class AppsFocus(Tool):
    spec = ToolSpec(
        name="apps.focus",
        title="Bring a window to the front",
        description="Bring the first open window whose title contains the text to the front.",
        input_model=FocusArgs,
        output_model=FocusResult,
        level=PermissionLevel.NORMAL,
        timeout_s=10,
    )

    async def run(self, args: FocusArgs, ctx: ExecutionContext) -> FocusResult:
        return FocusResult(title=await asyncio.to_thread(_focus_sync, args.title_contains))


# -- processes -------------------------------------------------------------------------------
class ProcArgs(StrictModel):
    sort: Literal["memory", "cpu", "name"] = "memory"
    name_contains: str | None = Field(default=None, max_length=80)
    limit: int = Field(default=15, ge=1, le=100)


class Proc(BaseModel):
    pid: int
    name: str
    memory_mb: float
    cpu_percent: float
    user: bool  # runs as the current user


class ProcResult(BaseModel):
    processes: list[Proc]
    total: int


def _procs_sync(args: ProcArgs) -> ProcResult:
    me = psutil.Process().username()
    # Two whole-system snapshots 0.5 s apart (core.winprocs): psutil per process held the GIL
    # for ~3.5 s and froze the GUI (Phase 17 soak test).
    first = system_processes()
    t0 = time.perf_counter()
    time.sleep(0.5)
    second = system_processes()
    elapsed = max(time.perf_counter() - t0, 1e-3)
    cores = psutil.cpu_count() or 1
    rows = []
    for pid, info in second.items():
        if pid == 0:  # "System Idle Process" is idle time, not a program
            continue
        if args.name_contains and args.name_contains.casefold() not in info.name.casefold():
            continue
        before = first.get(pid)
        busy = info.cpu_s - before.cpu_s if before else 0.0
        rows.append((pid, info.name, info.rss / 2**20, max(busy, 0.0) / elapsed / cores * 100))
    key = {
        "memory": lambda r: -r[2],
        "cpu": lambda r: -r[3],
        "name": lambda r: r[1].casefold(),
    }[args.sort]
    rows.sort(key=key)
    out = []
    for pid, name, mem, cpu in rows[: args.limit]:
        try:  # only for the rows shown: cheap, and denied for other users' processes
            user = psutil.Process(pid).username() == me
        except psutil.Error:
            user = False
        out.append(Proc(pid=pid, name=name, memory_mb=round(mem, 1), cpu_percent=round(cpu, 1),
                        user=user))  # fmt: skip
    return ProcResult(processes=out, total=len(rows))


class ProcsList(Tool):
    spec = ToolSpec(
        name="procs.list",
        title="List running programs",
        description="Running processes with memory (MB) and CPU (% of the whole processor), "
        "sorted by memory, cpu or name.",
        input_model=ProcArgs,
        output_model=ProcResult,
        level=PermissionLevel.READ,
        timeout_s=15,
        output_trust=TrustLevel.UNTRUSTED,  # names come from outside (Phase 16)
    )

    async def run(self, args: ProcArgs, ctx: ExecutionContext) -> ProcResult:
        return await asyncio.to_thread(_procs_sync, args)


class KillArgs(StrictModel):
    pid: int = Field(gt=4)
    expected_name: str = Field(description="The process name you expect, e.g. notepad.exe")


class KillResult(BaseModel):
    pid: int
    name: str
    stopped: bool


def _kill_target_sync(args: KillArgs) -> psutil.Process:
    try:
        p = psutil.Process(args.pid)
        name = p.name()
        user = p.username()
    except psutil.NoSuchProcess:
        raise JarvisError.of(ErrorCode.NOT_FOUND, f"There is no process {args.pid}.") from None
    except psutil.AccessDenied:
        raise JarvisError.of(
            ErrorCode.PERMISSION_DENIED,
            f"Process {args.pid} belongs to Windows or another account.",
        ) from None
    if name.casefold() != args.expected_name.casefold():
        raise JarvisError.of(
            ErrorCode.CONFLICT,
            f"Process {args.pid} is {name}, not {args.expected_name}.",
            hint="The list may be out of date; check procs.list again.",
        )
    me = psutil.Process()
    if name.casefold() in PROTECTED_PROCESSES or user != me.username():
        raise JarvisError.of(
            ErrorCode.PERMISSION_DENIED,
            f"JARVIS does not stop {name}: it is part of Windows or another account.",
        )
    if p.pid in {me.pid, *(a.pid for a in me.parents())}:
        raise JarvisError.of(ErrorCode.PERMISSION_DENIED, "JARVIS does not stop itself this way.")
    return p


class ProcsKill(Tool):
    spec = ToolSpec(
        name="procs.kill",
        title="Force a program to stop",
        description="Force-stop one process by pid (unsaved work is lost). expected_name must "
        "match. Refuses Windows, other users' and JARVIS's own processes. Prefer apps.close.",
        input_model=KillArgs,
        output_model=KillResult,
        level=PermissionLevel.NORMAL,
        risks=frozenset({RiskFlag.DESTRUCTIVE}),
        supports_preview=True,
        timeout_s=15,
    )

    async def preview(self, args: KillArgs, ctx: ExecutionContext) -> ActionPreview:
        p = await asyncio.to_thread(_kill_target_sync, args)
        try:
            path = p.exe()
            mem = p.memory_info().rss
        except psutil.Error:
            path, mem = None, None
        return ActionPreview(
            summary=f"Force-stop {p.name()} (pid {p.pid}); unsaved work in it is lost",
            items=[PreviewItem(action="force stop", source=path or p.name(), size=mem)],
            reversible=False,
        )

    async def run(self, args: KillArgs, ctx: ExecutionContext) -> KillResult:
        def kill() -> KillResult:
            p = _kill_target_sync(args)
            name = p.name()
            p.kill()
            try:
                p.wait(5)
                stopped = True
            except psutil.TimeoutExpired:
                stopped = False
            return KillResult(pid=args.pid, name=name, stopped=stopped)

        return await asyncio.to_thread(kill)


# -- open ------------------------------------------------------------------------------------
class OpenPathArgs(StrictModel):
    path: str


class OpenResult(BaseModel):
    opened: str


class SysOpenPath(Tool):
    spec = ToolSpec(
        name="sys.open_path",
        title="Open a file or folder",
        description="Open a file with its default app, or a folder in Explorer. Programs and "
        "scripts (.exe, .ps1, .msi, …) are asked about every time.",
        input_model=OpenPathArgs,
        output_model=OpenResult,
        level=PermissionLevel.NORMAL,
        timeout_s=15,
        path_args=(("path", "read"),),
    )

    def extra_risks(self, args: OpenPathArgs) -> frozenset[RiskFlag]:
        if Path(args.path).suffix.casefold() in PROGRAM_EXTENSIONS:
            return frozenset({RiskFlag.IRREVERSIBLE})  # running a program cannot be undone
        return frozenset()

    async def run(self, args: OpenPathArgs, ctx: ExecutionContext) -> OpenResult:
        if not await asyncio.to_thread(os.path.exists, args.path):
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"{args.path} does not exist.")
        await asyncio.to_thread(_shell_execute, args.path)
        return OpenResult(opened=args.path)


class OpenUrlArgs(StrictModel):
    url: str = Field(max_length=2000)

    @field_validator("url")
    @classmethod
    def _http(cls, v: str) -> str:
        parts = urlsplit(v.strip())
        if (
            parts.scheme.lower() not in ("http", "https")
            or not parts.netloc
            or any(c in v for c in "\r\n\x00 ")
        ):
            raise ValueError("only http:// or https:// web addresses can be opened")
        return v.strip()


class SysOpenUrl(Tool):
    spec = ToolSpec(
        name="sys.open_url",
        title="Open a web page",
        description="Open an http/https address in the default browser (nothing else: no file:, "
        "no app links).",
        input_model=OpenUrlArgs,
        output_model=OpenResult,
        level=PermissionLevel.NORMAL,
        risks=frozenset({RiskFlag.NETWORK}),
        timeout_s=15,
    )

    async def run(self, args: OpenUrlArgs, ctx: ExecutionContext) -> OpenResult:
        await asyncio.to_thread(_shell_execute, args.url)
        return OpenResult(opened=args.url)
