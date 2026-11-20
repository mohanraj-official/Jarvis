"""All running processes in one Windows call (``NtQuerySystemInformation``).

Why not psutil for listings: for processes it may not open (system services, other users'
programs: about half of them), psutil falls back to a full system snapshot *per process* while
holding the GIL. Listing ~300 processes then costs ~3.5 s of GIL time and froze the GUI for up
to 1.4 s (found by the Phase 17 soak test). This module takes one snapshot for all processes
(a few ms, GIL released during the call) with the same numbers psutil reports: working set
(RSS) and kernel + user CPU time.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass

_SYSTEM_PROCESS_INFORMATION = 5
_STATUS_INFO_LENGTH_MISMATCH = 0xC0000004
_TICKS = 10_000_000  # 100-ns units per second


class _UnicodeString(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT),
                ("Buffer", ctypes.c_void_p)]  # fmt: skip


class _ProcessInfo(ctypes.Structure):
    """SYSTEM_PROCESS_INFORMATION (the documented prefix; threads follow each entry)."""

    _fields_ = [
        ("NextEntryOffset", wintypes.ULONG),
        ("NumberOfThreads", wintypes.ULONG),
        ("WorkingSetPrivateSize", ctypes.c_longlong),
        ("HardFaultCount", wintypes.ULONG),
        ("NumberOfThreadsHighWatermark", wintypes.ULONG),
        ("CycleTime", ctypes.c_ulonglong),
        ("CreateTime", ctypes.c_longlong),
        ("UserTime", ctypes.c_longlong),
        ("KernelTime", ctypes.c_longlong),
        ("ImageName", _UnicodeString),
        ("BasePriority", ctypes.c_long),
        ("UniqueProcessId", ctypes.c_void_p),
        ("InheritedFromUniqueProcessId", ctypes.c_void_p),
        ("HandleCount", wintypes.ULONG),
        ("SessionId", wintypes.ULONG),
        ("UniqueProcessKey", ctypes.c_void_p),
        ("PeakVirtualSize", ctypes.c_size_t),
        ("VirtualSize", ctypes.c_size_t),
        ("PageFaultCount", wintypes.ULONG),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
    ]


@dataclass(frozen=True, slots=True)
class ProcInfo:
    pid: int
    name: str
    rss: int  # bytes (working set), as psutil's memory_info().rss
    cpu_s: float  # kernel + user time, seconds
    threads: int
    handles: int
    session: int


def _query() -> ctypes.Array:
    ntdll = ctypes.WinDLL("ntdll")
    fn = ntdll.NtQuerySystemInformation
    fn.restype = ctypes.c_ulong
    fn.argtypes = [wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    size = 512 * 1024
    for _ in range(8):  # the list can grow between the size query and the call
        buf = ctypes.create_string_buffer(size)
        needed = wintypes.ULONG(0)
        status = fn(_SYSTEM_PROCESS_INFORMATION, buf, size, ctypes.byref(needed))
        if status == 0:
            return buf
        if status != _STATUS_INFO_LENGTH_MISMATCH:
            raise OSError(f"NtQuerySystemInformation failed: 0x{status:08X}")
        size = max(size * 2, needed.value + 64 * 1024)
    raise OSError("NtQuerySystemInformation: process list kept growing")


def system_processes() -> dict[int, ProcInfo]:
    """Every process, keyed by pid. Windows only."""
    if os.name != "nt":  # pragma: no cover - JARVIS runs on Windows
        raise OSError("system_processes() needs Windows")
    buf = _query()
    base = ctypes.addressof(buf)
    out: dict[int, ProcInfo] = {}
    offset = 0
    while True:
        e = _ProcessInfo.from_address(base + offset)
        pid = int(e.UniqueProcessId or 0)
        if e.ImageName.Buffer and e.ImageName.Length:
            name = ctypes.wstring_at(e.ImageName.Buffer, e.ImageName.Length // 2)
        else:
            name = "System Idle Process" if pid == 0 else "?"
        out[pid] = ProcInfo(
            pid=pid,
            name=name,
            rss=int(e.WorkingSetSize),
            cpu_s=(e.UserTime + e.KernelTime) / _TICKS,
            threads=int(e.NumberOfThreads),
            handles=int(e.HandleCount),
            session=int(e.SessionId),
        )
        if not e.NextEntryOffset:
            return out
        offset += e.NextEntryOffset
