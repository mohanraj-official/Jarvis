"""Screen capture (FR-VIS-001) with mss; window list via Win32. Runs in worker threads.

Coordinates are physical pixels: JARVIS is per-monitor DPI aware (Qt) and mss captures in
physical pixels, so window rectangles from ``GetWindowRect`` line up with captures on every
monitor and scaling level.
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
from ctypes import wintypes
from dataclasses import dataclass

from PIL import Image, ImageFilter

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.vision.exclusions import Rect, WindowInfo, blur_regions, intersect, is_excluded

log = logging.getLogger(__name__)
user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None


@dataclass
class Capture:
    image: Image.Image
    rect: Rect  # what was captured, in screen coordinates
    source: str  # "screen", "monitor 2", "window: …", "region"
    blurred: list[str]  # titles of excluded windows that were blurred


def _window_rect(hwnd: int) -> Rect:
    r = wintypes.RECT()
    # DWM extended frame bounds exclude the invisible resize border (more exact than GetWindowRect)
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r))
    except OSError:
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def _process_name(hwnd: int) -> str:
    import psutil

    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name()
    except (psutil.Error, ValueError):
        return ""


def list_windows() -> list[WindowInfo]:
    """Visible top-level windows with a title, front to back."""
    if user32 is None:
        return []
    out: list[WindowInfo] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        cloaked = ctypes.c_int(0)
        with contextlib.suppress(OSError):
            ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
        if cloaked.value:
            return True  # hidden UWP frames, other virtual desktops
        out.append(WindowInfo(int(hwnd), buf.value, _process_name(hwnd), _window_rect(hwnd),
                              bool(user32.IsIconic(hwnd))))  # fmt: skip
        return True

    user32.EnumWindows(cb, 0)
    return out


def foreground_window() -> WindowInfo | None:
    if user32 is None:
        return None
    hwnd = user32.GetForegroundWindow()
    return next((w for w in list_windows() if w.hwnd == hwnd), None)


def monitors() -> list[Rect]:
    import mss

    with mss.MSS() as s:
        return [(m["left"], m["top"], m["left"] + m["width"], m["top"] + m["height"])
                for m in s.monitors[1:]]  # fmt: skip


def grab(rect: Rect) -> Image.Image:
    import mss

    left, top, right, bottom = rect
    with mss.MSS() as s:
        shot = s.grab({"left": left, "top": top, "width": right - left, "height": bottom - top})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def blur(image: Image.Image, rects: list[Rect]) -> Image.Image:
    for r in rects:
        box = (max(0, r[0]), max(0, r[1]), min(image.width, r[2]), min(image.height, r[3]))
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        region = image.crop(box)
        small = region.resize((max(1, region.width // 24), max(1, region.height // 24)))
        image.paste(small.resize(region.size).filter(ImageFilter.GaussianBlur(8)), box)
    return image


def capture(
    target: str,
    *,
    excluded_processes: list[str],
    excluded_titles: list[str],
    window_title: str | None = None,
    monitor: int | None = None,
    region: Rect | None = None,
) -> Capture:
    """``target``: "screen" (all monitors), "monitor", "active_window", "window" (by title) or
    "region" (screen rectangle chosen by the user)."""
    windows = list_windows()
    if target == "screen":
        mons = monitors()
        rect = (min(m[0] for m in mons), min(m[1] for m in mons),
                max(m[2] for m in mons), max(m[3] for m in mons))  # fmt: skip
        source = "screen"
    elif target == "monitor":
        mons = monitors()
        i = (monitor or 1) - 1
        if not 0 <= i < len(mons):
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"There is no monitor {monitor}.")
        rect, source = mons[i], f"monitor {i + 1}"
    elif target in ("active_window", "window"):
        w = (
            foreground_window()
            if target == "active_window"
            else _find_window(windows, window_title)
        )
        if w is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"No open window matches “{window_title}”.")
        if is_excluded(w, excluded_processes, excluded_titles):
            raise JarvisError.of(
                ErrorCode.PERMISSION_DENIED,
                f"“{w.title}” is on the list of windows JARVIS never captures.",
                hint="Change the list in Settings → Vision if this is wrong.",
            )
        if w.minimized:
            raise JarvisError.of(ErrorCode.CONFLICT, f"“{w.title}” is minimised.")
        rect, source = w.rect, f"window: {w.title}"
        mons = monitors()
        screen = (min(m[0] for m in mons), min(m[1] for m in mons),
                  max(m[2] for m in mons), max(m[3] for m in mons))  # fmt: skip
        rect = intersect(rect, screen) or rect
    elif target == "region":
        if region is None or region[2] - region[0] < 8 or region[3] - region[1] < 8:
            raise JarvisError.of(ErrorCode.VALIDATION, "Choose a larger area.")
        rect, source = region, "region"
    else:
        raise JarvisError.of(ErrorCode.VALIDATION, f"Unknown capture target {target!r}.")
    image = grab(rect)
    regions = blur_regions(windows, rect, excluded_processes, excluded_titles)
    if target in ("active_window", "window"):
        own = source.removeprefix("window: ")
        regions = [(t, r) for t, r in regions if t != own]
    image = blur(image, [r for _, r in regions])
    return Capture(image, rect, source, [t for t, _ in regions])


def _find_window(windows: list[WindowInfo], title: str | None) -> WindowInfo | None:
    if not title:
        return None
    t = title.lower()
    for w in windows:  # front to back: the most recent match wins
        if not w.minimized and (
            t in w.title.lower() or t == w.process.lower().removesuffix(".exe")
        ):
            return w
    return next((w for w in windows if t in w.title.lower()), None)
