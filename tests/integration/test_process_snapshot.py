"""Process listings running at the same time must not see each other's attributes.

Found by the Phase 17 soak test: ``procs.list`` failed with ``KeyError: 'username'`` when
another ``psutil.process_iter(attrs)`` ran at the same moment, because psutil shares one
cached ``info`` dict per process between listings.
"""

from __future__ import annotations

import threading

import psutil
import pytest

from jarvis.tools.builtin.apps import ProcArgs, _procs_sync, _user_processes

pytestmark = pytest.mark.integration


@pytest.mark.timing
def test_listing_does_not_starve_other_threads() -> None:
    """NFR-PERF-001: the old psutil-per-process listing held the GIL for ~3.5 s and froze the
    GUI for up to 1.4 s at a time. A 10 ms ticker on this thread must keep ticking."""
    import time

    done = threading.Event()
    result = {}

    def listing() -> None:
        result["r"] = _procs_sync(ProcArgs(sort="cpu", limit=10))
        done.set()

    t = threading.Thread(target=listing)
    t.start()
    worst, last = 0.0, time.perf_counter()
    while not done.is_set():
        time.sleep(0.01)
        now = time.perf_counter()
        worst, last = max(worst, now - last - 0.01), now
    t.join()
    assert result["r"].total > 20
    assert worst < 0.1, f"another thread was held up for {worst * 1000:.0f} ms"


def test_listing_survives_a_concurrent_process_iter() -> None:
    stop = threading.Event()

    def other_listing() -> None:  # e.g. the System Monitor, with different attributes
        while not stop.is_set():
            for p in psutil.process_iter(["name"]):
                _ = p.info

    t = threading.Thread(target=other_listing, daemon=True)
    t.start()
    try:
        for _ in range(6):
            res = _procs_sync(ProcArgs(sort="memory", limit=5))
            assert res.total > 0 and res.processes
            assert _user_processes("python.exe") is not None
    finally:
        stop.set()
        t.join(5)
