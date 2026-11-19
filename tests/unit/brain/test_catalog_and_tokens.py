from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.brain.catalog import hardware_fit, load_catalog
from jarvis.brain.tokens import estimate_messages, estimate_tokens, fit_history
from jarvis.contracts.llm import PROFILES, ChatMessage

pytestmark = pytest.mark.unit
CATALOG = Path(__file__).resolve().parents[3] / "config" / "model_catalog.toml"


def test_catalog_is_valid_and_complete() -> None:
    cat = load_catalog(CATALOG)
    assert cat.catalog_version
    profiles = {m.profile for m in cat.models}
    assert set(PROFILES) <= profiles, "every profile needs at least one catalog model"
    for m in cat.models:
        assert m.ram_mb * 2**20 > m.size_bytes, f"{m.tag}: RAM estimate below file size"
        assert m.license_kind != "non_commercial" or not m.recommended


def test_recommended_models_are_open_and_fit() -> None:
    cat = load_catalog(CATALOG)
    total_mb = 16 * 1024
    for m in cat.models:
        if m.recommended:
            assert m.license_kind == "open"
            assert hardware_fit(m.ram_mb, total_mb) == "good"
    assert cat.get("qwen3:4b").profile == "balanced"
    assert cat.get("nope:1") is None


def test_duplicate_tags_rejected(tmp_path: Path) -> None:
    text = CATALOG.read_text(encoding="utf-8")
    first = text.index("[[models]]")
    block_end = text.index("[[models]]", first + 1)
    (tmp_path / "c.toml").write_text(text + "\n" + text[first:block_end], encoding="utf-8")
    with pytest.raises(ValueError):
        load_catalog(tmp_path / "c.toml")


@pytest.mark.parametrize("ram,fit", [(3600, "good"), (6800, "slow"), (9000, "too_large")])
def test_hardware_fit_for_16gb(ram: int, fit: str) -> None:
    assert hardware_fit(ram, 16 * 1024) == fit


def test_token_estimates_and_history_budget() -> None:
    assert estimate_tokens("") == 0
    assert 20 <= estimate_tokens("x" * 100) <= 40
    system = [ChatMessage(role="system", content="You are JARVIS.")]
    history = [
        ChatMessage(role="user" if i % 2 == 0 else "assistant", content="word " * 200)
        for i in range(30)
    ]
    msgs, dropped = fit_history(system, history, num_ctx=4096)
    assert msgs[0].role == "system"
    assert dropped > 0
    assert estimate_messages(msgs) <= 4096 * 0.75
    assert msgs[-1] is history[-1]  # most recent messages are kept
