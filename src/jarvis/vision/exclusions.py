"""Windows that must never be captured (FR-VIS-005): matching and the blur-rectangle maths.

Pure functions (testable without a screen). A window is excluded when its process name or
its title matches the lists in ``vision`` settings (password managers, Windows Security,
banking). Full-screen captures blur the rectangles of visible excluded windows; a capture of an
excluded window itself is refused.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

Rect = tuple[int, int, int, int]  # left, top, right, bottom (physical pixels)


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    process: str  # executable name, e.g. "keepass.exe"
    rect: Rect
    minimized: bool = False


def is_excluded(w: WindowInfo, processes: Iterable[str], titles: Iterable[str]) -> bool:
    proc = w.process.lower()
    if any(proc == p.lower() for p in processes):
        return True
    title = w.title.lower()
    return any(t.strip() and t.lower() in title for t in titles)


def intersect(a: Rect, b: Rect) -> Rect | None:
    left, top = max(a[0], b[0]), max(a[1], b[1])
    right, bottom = min(a[2], b[2]), min(a[3], b[3])
    if right <= left or bottom <= top:
        return None
    return (left, top, right, bottom)


def to_image_rect(screen_rect: Rect, capture: Rect, scale: float = 1.0) -> Rect | None:
    """A screen rectangle → pixel rectangle inside a capture of ``capture`` (screen coordinates)
    that was resized by ``scale``; ``None`` when they do not overlap."""
    hit = intersect(screen_rect, capture)
    if hit is None:
        return None
    ox, oy = capture[0], capture[1]
    return (
        int((hit[0] - ox) * scale),
        int((hit[1] - oy) * scale),
        round((hit[2] - ox) * scale),
        round((hit[3] - oy) * scale),
    )


def blur_regions(
    windows: Iterable[WindowInfo], capture: Rect, processes: Iterable[str], titles: Iterable[str]
) -> list[tuple[str, Rect]]:
    """(title, image rect) of every visible excluded window inside the capture."""
    processes, titles = list(processes), list(titles)
    out = []
    for w in windows:
        if w.minimized or not is_excluded(w, processes, titles):
            continue
        r = to_image_rect(w.rect, capture)
        if r is not None:
            out.append((w.title, r))
    return out


def scale_bbox(bbox: tuple[float, float, float, float], factor: float) -> tuple[int, int, int, int]:
    """OCR box (x, y, w, h) found on an image scaled by ``factor`` → original image pixels."""
    x, y, w, h = bbox
    return (round(x / factor), round(y / factor), round(w / factor), round(h / factor))


def fit_within(width: int, height: int, max_side: int) -> tuple[int, int]:
    """Size that keeps the aspect ratio with the long side at most ``max_side``."""
    long = max(width, height)
    if long <= max_side:
        return width, height
    f = max_side / long
    return max(1, round(width * f)), max(1, round(height * f))
