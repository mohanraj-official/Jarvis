"""Phase 13 UI: progress with ETA on the chat action card, result rows with media details, and the
transcript viewer (click a line to copy it)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QPushButton

from jarvis.ui.components import transcript_view
from jarvis.ui.components.action_card import ActionCard
from jarvis.ui.components.transcript_view import TranscriptDialog, transcript_rows

pytestmark = pytest.mark.ui

SRT = """1
00:00:01,000 --> 00:00:03,500
Welcome to this short
recording about assistants.

2
01:00:04,000 --> 01:00:06,000
Late caption.
"""


def test_progress_then_media_rows(qtbot, tmp_path: Path, monkeypatch) -> None:
    card = ActionCard("c1", "Make subtitles", "media.subtitles")
    qtbot.addWidget(card)
    card.set_progress(None, "Extracting audio")
    assert card._progress.maximum() == 0  # busy
    card.set_progress(0.4, "1:20 of 4:00 · about 2:10 left")
    assert card._progress.value() == 400 and "about 2:10 left" in card._progress_text.text()
    srt = tmp_path / "lecture.srt"
    srt.write_text(SRT, encoding="utf-8")
    mp4 = tmp_path / "lecture-subtitled.mp4"
    mp4.write_bytes(b"x")
    card.set_status("ok")
    card.set_files([str(tmp_path / "lecture.mp4")], [str(srt), str(mp4)],
                   ["8 captions, language en", "lecture-subtitled.mp4: 18.6 s, mov, 0.2 MB; video h264 640×360"])  # fmt: skip
    assert card._progress.isHidden()
    labels = [b.text() for b in card.findChildren(QPushButton)]
    assert (
        labels.count("View") == 1 and labels.count("Open") == 2 and labels.count("Open folder") == 1
    )
    texts = " ".join(lbl.text() for lbl in card.findChildren(type(card._progress_text)))
    assert "lecture.srt · 8 captions" in texts and "640×360" in texts
    opened = []
    monkeypatch.setattr(
        transcript_view.TranscriptDialog, "exec", lambda self: opened.append(self) or 0
    )
    next(b for b in card.findChildren(QPushButton) if b.text() == "View").click()
    assert opened and opened[0].list.count() == 2
    card.set_files([], [str(srt)], [])  # idempotent
    assert [b.text() for b in card.findChildren(QPushButton)].count("View") == 1


def test_transcript_rows_from_srt_and_txt(tmp_path: Path) -> None:
    srt = tmp_path / "a.srt"
    srt.write_text(SRT, encoding="utf-8")
    assert transcript_rows(srt) == ["[00:01] Welcome to this short recording about assistants.",
                                    "[1:00:04] Late caption."]  # fmt: skip
    vtt = tmp_path / "a.vtt"
    vtt.write_text("WEBVTT\n\n00:00:02.000 --> 00:00:03.000\nHi\n", encoding="utf-8")
    assert transcript_rows(vtt) == ["[00:02] Hi"]
    txt = tmp_path / "a-transcript.txt"
    txt.write_text("Transcript of a.mp3\n\n[00:05] hello\n[00:09] world\n", encoding="utf-8")
    assert transcript_rows(txt) == ["Transcript of a.mp3", "[00:05] hello", "[00:09] world"]


def test_transcript_dialog_copies_lines(qtbot, tmp_path: Path) -> None:
    txt = tmp_path / "t.txt"
    txt.write_text("[00:01] one\n[00:02] two\n", encoding="utf-8")
    dlg = TranscriptDialog(str(txt))
    qtbot.addWidget(dlg)
    dlg._copy_item(dlg.list.item(1))
    assert QGuiApplication.clipboard().text() == "[00:02] two" and dlg.status.text() == "Copied."
    dlg._copy_all()
    assert QGuiApplication.clipboard().text() == "[00:01] one\n[00:02] two"
    missing = TranscriptDialog(str(tmp_path / "gone.txt"))
    qtbot.addWidget(missing)
    assert "Could not read" in missing.list.item(0).text()
