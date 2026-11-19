from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from jarvis.core.logging import setup_logging, shutdown_logging
from jarvis.core.redact import REDACTED, redact, redact_text

pytestmark = pytest.mark.unit

SECRETS = [
    "ghp_" + "a" * 36,
    "github_pat_" + "B" * 40,
    "sk-" + "x1" * 12,
    "AKIA" + "ABCDEFGHIJKLMNOP",
    "xoxb-123456789012-abcdef",
]


@pytest.mark.parametrize("secret", SECRETS)
def test_token_patterns_redacted(secret: str) -> None:
    out = redact_text(f"token is {secret} ok")
    assert secret not in out
    assert REDACTED in out


@pytest.mark.parametrize(
    "text",
    [
        "password=hunter2",
        'password: "hunter2"',
        '{"api_key": "hunter2"}',
        "Authorization: Bearer abcdefghijklmnop",
        "client_secret='hunter2'",
    ],
)
def test_key_value_redacted(text: str) -> None:
    assert "hunter2" not in redact_text(text)
    assert "abcdefghijklmnop" not in redact_text(text)


def test_private_key_block() -> None:
    block = "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
    assert "MIIabc" not in redact_text(f"x {block} y")


def test_structures_and_sensitive_keys() -> None:
    data = {"user": "me", "password": "p", "nested": [{"token": "t"}, "ghp_" + "c" * 36]}
    out = redact(data)
    assert out["user"] == "me"
    assert out["password"] == REDACTED
    assert out["nested"][0]["token"] == REDACTED
    assert REDACTED in out["nested"][1]


def test_harmless_text_unchanged() -> None:
    text = "Moved 37 files from Downloads to Documents\\Invoices"
    assert redact_text(text) == text


def test_log_file_is_json_and_redacted(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "jarvis.log"
    setup_logging(log_file, "DEBUG", console=False)
    try:
        log = logging.getLogger("jarvis.test")
        log.info("connecting with password=%s", "hunter2", extra={"auth": "Bearer zzzzzzzzzzzz"})
        try:
            raise ValueError("bad token ghp_" + "d" * 36)
        except ValueError:
            log.exception("failure")
    finally:
        shutdown_logging()
    lines = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    assert lines[0]["level"] == "INFO" and lines[0]["logger"] == "jarvis.test"
    raw = log_file.read_text(encoding="utf-8")
    assert "hunter2" not in raw
    assert "zzzzzzzzzzzz" not in raw
    assert "d" * 36 not in raw
    assert "exc" in lines[1]
