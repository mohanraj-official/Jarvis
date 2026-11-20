"""Fault injection through the whole app (prompt 17 §11–12, NFR-REL-003, NFR-USE-003).

- the AI engine dies in the middle of an answer (a stand-in Ollama server drops the
  connection mid-stream; the real OllamaProvider talks to it);
- the disk fills up while a tool writes a file (ENOSPC injected at the write).

Covered elsewhere and referenced in the release-readiness report: corrupt settings
(``test_runtime_and_app.py::test_corrupt_settings_still_start``), a crash during a task
(SC-17, ``test_task_resume.py``), an unplugged microphone
(``test_voice.py::test_unplugged_microphone_is_noticed_and_closed``), Ollama not running at
all (``test_model_manager.py``, ``test_models_page.py``).
"""

from __future__ import annotations

import errno
import json
import socketserver
import threading
from pathlib import Path

import pytest

from jarvis.brain.providers.ollama import OllamaProvider
from jarvis.contracts.tools import ToolCall

pytestmark = [pytest.mark.e2e, pytest.mark.ui]


class _ChatHandler(socketserver.BaseRequestHandler):
    """Just enough of Ollama's /api/chat: NDJSON in HTTP chunks. In "drop" mode it sends two
    pieces of the answer and then closes the socket without finishing the body."""

    mode = "drop"

    def handle(self) -> None:
        f = self.request.makefile("rb")
        length = 0
        while (line := f.readline()) not in (b"\r\n", b""):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":")[1])
        f.read(length)
        out = self.request.makefile("wb")
        out.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\n"
                  b"Transfer-Encoding: chunked\r\n\r\n")  # fmt: skip

        def chunk(obj: dict) -> None:
            data = (json.dumps(obj) + "\n").encode()
            out.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
            out.flush()

        chunk({"message": {"role": "assistant", "content": "The answer "}, "done": False})
        chunk({"message": {"role": "assistant", "content": "is "}, "done": False})
        if self.mode == "drop":
            self.request.close()  # the engine died: no more chunks, no end of body
            return
        chunk({"message": {"role": "assistant", "content": "42."}, "done": False})
        chunk({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
               "prompt_eval_count": 5, "eval_count": 3, "eval_duration": 1_000_000})  # fmt: skip
        out.write(b"0\r\n\r\n")
        out.flush()


@pytest.fixture
def engine():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _ChatHandler)
    server.daemon_threads = True
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield server
    server.shutdown()
    server.server_close()


def test_engine_dying_mid_answer_is_a_clear_error_and_the_app_recovers(app, engine, caplog) -> None:
    real = OllamaProvider(f"http://127.0.0.1:{engine.server_address[1]}")
    app.fake.stream = real.stream  # the real provider's streaming code against the dying server
    _ChatHandler.mode = "drop"
    cid, msg = app.ask("What is six times seven?")
    err = msg.metadata.get("error") or {}
    assert msg.status == "error", msg
    assert "stopped while answering" in err.get("message", ""), err
    assert err.get("hint") and err.get("retryable") is True
    assert msg.content.startswith("The answer is")  # what arrived is kept, not thrown away
    assert "chat turn crashed" not in caplog.text  # an expected outage, not a JARVIS bug
    _ChatHandler.mode = "ok"  # Ollama is back: the same conversation carries on
    _cid, again = app.ask("What is six times seven?", cid=cid)
    assert again.status == "complete" and again.content == "The answer is 42."
    app.run(real.aclose())


def test_disk_full_while_writing_is_a_clear_error(app, monkeypatch) -> None:
    target = app.home / "notes" / "todo.txt"
    target.parent.mkdir()
    real_open = Path.open

    class FullDisk:  # writes a little, then the disk is full
        def __init__(self, fh) -> None:
            self.fh = fh

        def write(self, s: str) -> int:
            self.fh.write(s[:3])
            self.fh.flush()
            raise OSError(errno.ENOSPC, "There is not enough space on the disk", str(target))

        def __enter__(self):
            return self

        def __exit__(self, *exc) -> None:
            self.fh.close()

    def open_on_full_disk(self, mode="r", *a, **kw):
        fh = real_open(self, mode, *a, **kw)
        return FullDisk(fh) if self.parent == target.parent and mode[0] in "wa" else fh

    monkeypatch.setattr(Path, "open", open_on_full_disk)
    app.answers = ["allow_once"]
    res = app.run(app.services.executor.execute(
        ToolCall(tool="fs.write_text", args={"path": str(target), "text": "buy milk"})))  # fmt: skip
    assert res.status == "error", res
    assert "space" in res.error.message.lower() or "disk" in res.error.message.lower(), res.error
    assert "Unexpected error" not in res.error.message
    assert not target.exists() and not list(target.parent.iterdir())  # no partial file left
    monkeypatch.undo()
    app.answers = ["allow_once"]
    ok = app.run(app.services.executor.execute(
        ToolCall(tool="fs.write_text", args={"path": str(target), "text": "buy milk"})))  # fmt: skip
    assert ok.status == "ok" and target.read_text(encoding="utf-8") == "buy milk"
