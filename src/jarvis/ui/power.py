"""Windows power throttling (EcoQoS) control for JARVIS's own process (ADR-025).

Windows 11 runs processes whose window is not in front on efficiency cores at low clock speed.
While a local model streams an answer, that made a 4 ms Markdown render take 30–70 ms and
stalled the GUI for up to 280 ms (measured; NFR-PERF-001 allows 100 ms). With throttling
switched off for JARVIS the same stream had no stall above 27 ms.

``PowerQoS`` asks for full speed only while something holds it (an answer is streaming) and
gives the decision back to Windows as soon as the last holder releases, so an idle JARVIS in
the tray keeps saving battery. Only JARVIS's own process is changed; never other programs.
"""

from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger(__name__)

PROCESS_POWER_THROTTLING = 4  # PROCESS_INFORMATION_CLASS.ProcessPowerThrottling
PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 0x1


class _PowerThrottlingState(ctypes.Structure):
    _fields_ = [
        ("Version", ctypes.c_ulong),
        ("ControlMask", ctypes.c_ulong),
        ("StateMask", ctypes.c_ulong),
    ]


def _set_execution_speed_throttling(throttle: bool | None) -> bool:
    """``False`` = never throttle, ``True`` = always throttle, ``None`` = let Windows decide."""
    if sys.platform != "win32":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetProcessInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_ulong,
    ]
    state = _PowerThrottlingState(
        PROCESS_POWER_THROTTLING_CURRENT_VERSION,
        0 if throttle is None else PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
        PROCESS_POWER_THROTTLING_EXECUTION_SPEED if throttle else 0,
    )
    ok = bool(
        kernel32.SetProcessInformation(
            kernel32.GetCurrentProcess(),
            PROCESS_POWER_THROTTLING,
            ctypes.byref(state),
            ctypes.sizeof(state),
        )
    )
    if not ok:
        log.warning("power throttling change refused", extra={"winerror": ctypes.get_last_error()})
    return ok


class PowerQoS:
    """Reference-counted "full speed while busy" switch. GUI thread only."""

    def __init__(self) -> None:
        self._holders: set[str] = set()
        self.full_speed = False

    def hold(self, key: str) -> None:
        self._holders.add(key)
        if not self.full_speed:
            self.full_speed = _set_execution_speed_throttling(False)
            log.debug("full speed requested (%s)", key)

    def release(self, key: str) -> None:
        self._holders.discard(key)
        if not self._holders and self.full_speed:
            _set_execution_speed_throttling(None)
            self.full_speed = False
            log.debug("power throttling handed back to Windows")

    def release_all(self) -> None:
        for key in list(self._holders):
            self.release(key)
