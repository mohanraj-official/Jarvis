"""GUI-thread stall detector (NFR-PERF-001). A 50 ms timer measures its own lateness; any gap
above the threshold means the event loop was blocked for that long."""

from __future__ import annotations

import logging
import time

from PySide6.QtCore import QObject, Qt, QTimer

log = logging.getLogger(__name__)


class StallWatchdog(QObject):
    def __init__(
        self, interval_ms: int = 50, threshold_ms: float = 150.0, parent: QObject | None = None
    ):
        super().__init__(parent)
        self.interval_ms = interval_ms
        self.threshold_ms = threshold_ms
        self.max_gap_ms = 0.0
        self.stalls = 0
        self.ticks = 0
        self.stall_log: list[tuple[float, float]] = []
        self._last = 0.0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self.reset()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def reset(self) -> None:
        self.max_gap_ms = 0.0
        self.stalls = 0
        self.ticks = 0
        self.stall_log: list[tuple[float, float]] = []  # (perf_counter at end of stall, ms)
        self._last = time.perf_counter()

    def _tick(self) -> None:
        now = time.perf_counter()
        gap = (now - self._last) * 1000 - self.interval_ms
        self._last = now
        self.ticks += 1
        self.max_gap_ms = max(self.max_gap_ms, gap)
        if gap > self.threshold_ms:
            self.stalls += 1
            if len(self.stall_log) < 100:
                self.stall_log.append((now, gap))
            log.warning("GUI thread stalled", extra={"stall_ms": round(gap)})
