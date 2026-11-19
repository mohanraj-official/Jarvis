"""PowerQoS (ADR-025): full speed only while held, handed back to Windows afterwards."""

from __future__ import annotations

import sys

import pytest

from jarvis.ui import power
from jarvis.ui.power import PowerQoS

pytestmark = pytest.mark.ui


def test_hold_and_release_are_reference_counted(monkeypatch) -> None:
    calls: list[bool | None] = []
    monkeypatch.setattr(power, "_set_execution_speed_throttling", lambda v: calls.append(v) or True)
    qos = PowerQoS()
    qos.hold("a")
    qos.hold("b")
    assert qos.full_speed and calls == [False]  # one request for two holders
    qos.release("a")
    assert qos.full_speed and calls == [False]
    qos.release("b")
    assert not qos.full_speed and calls == [False, None]  # back to "Windows decides"
    qos.release("b")  # releasing twice is harmless
    assert calls == [False, None]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows API")
def test_real_api_accepts_both_states() -> None:
    """Changes only this test process, and restores the default."""
    assert power._set_execution_speed_throttling(False)
    assert power._set_execution_speed_throttling(None)
