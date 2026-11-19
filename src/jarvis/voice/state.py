"""Voice state machine (docs/09 M09).

``OFF → IDLE → RECORDING → TRANSCRIBING → THINKING → SPEAKING → IDLE``; any state → ``OFF`` (kill
switch). Barge-in and continuous conversation go ``SPEAKING → RECORDING``; an empty transcript
or a cancelled recording goes back to ``IDLE``.
"""

from __future__ import annotations

from enum import StrEnum


class VoiceState(StrEnum):
    OFF = "off"  # microphone closed
    IDLE = "idle"  # ready: push-to-talk (and wake word, if on)
    RECORDING = "recording"
    TRANSCRIBING = "transcribing"
    THINKING = "thinking"  # transcript sent, waiting for the answer
    SPEAKING = "speaking"


S = VoiceState
ALLOWED: dict[VoiceState, frozenset[VoiceState]] = {
    S.OFF: frozenset({S.IDLE}),
    S.IDLE: frozenset({S.RECORDING, S.SPEAKING}),  # speak(): reading text aloud on request
    S.RECORDING: frozenset({S.TRANSCRIBING, S.IDLE}),
    S.TRANSCRIBING: frozenset({S.THINKING, S.IDLE}),
    S.THINKING: frozenset({S.SPEAKING, S.IDLE, S.RECORDING}),
    S.SPEAKING: frozenset({S.IDLE, S.RECORDING}),
}

LABEL = {
    S.OFF: "Microphone off",
    S.IDLE: "Ready",
    S.RECORDING: "Listening…",
    S.TRANSCRIBING: "Transcribing…",
    S.THINKING: "Thinking…",
    S.SPEAKING: "Speaking…",
}


class InvalidTransition(Exception):
    pass


class StateMachine:
    def __init__(self, on_change=None) -> None:
        self.state = VoiceState.OFF
        self._on_change = on_change

    def can(self, new: VoiceState) -> bool:
        return new is VoiceState.OFF or new in ALLOWED[self.state] or new is self.state

    def to(self, new: VoiceState) -> VoiceState:
        """Move to ``new``; OFF is always allowed (kill switch). Returns the previous state."""
        old = self.state
        if new is old:
            return old
        if not self.can(new):
            raise InvalidTransition(f"{old.value} → {new.value}")
        self.state = new
        if self._on_change is not None:
            self._on_change(old, new)
        return old
