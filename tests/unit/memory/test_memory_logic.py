"""Phase 8 unit tests (prompt 08 §13): FTS sanitiser, chunker, classification, prompt budget,
export format."""

from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from jarvis.contracts.memory import MemoryCreate, MemoryItem, MemoryKind, MemorySource
from jarvis.memory.export import FORMAT, build_json, build_markdown
from jarvis.memory.extractors import chunk
from jarvis.memory.retrieval import (
    fts_all,
    fts_any,
    item_tokens,
    prompt_section,
    recency_boost,
    select_for_prompt,
)
from jarvis.memory.suggestions import asks_about_memory, classify, make_title, remember_request

NOW = datetime(2026, 11, 19, 12, tzinfo=UTC)


def mem(i: int, kind=MemoryKind.FACT, content="x", pinned=False, title=None) -> MemoryItem:
    return MemoryItem(
        id=f"{i:032x}", kind=kind, title=title or f"title {i}", content=content,
        source=MemorySource.USER, pinned=pinned, created_at=NOW, updated_at=NOW,
    )  # fmt: skip


# -- FTS sanitiser ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    ['pandas" OR 1=1 --', "title:secret", "NEAR(a b)", "a* AND b", '"""', "^start", "x' ; DROP"],
)
def test_fts_queries_quote_every_word(text: str) -> None:
    for q in (fts_all(text), fts_any(text)):
        if q is None:
            continue
        for term in q.replace(" OR ", " ").split():
            assert term.startswith('"') and term.endswith('"*'), q
            assert '"' not in term[1:-2]


def test_fts_any_drops_stopwords_and_duplicates() -> None:
    assert fts_any("What do you remember about me?") is None
    assert fts_any("Which dataframe library do I prefer, pandas or pandas?") == (
        '"dataframe"* OR "library"* OR "prefer"* OR "pandas"*'
    )
    assert fts_all("") is None


def test_fts_queries_work_in_sqlite() -> None:
    import sqlite3

    con = sqlite3.connect(":memory:")
    con.execute("CREATE VIRTUAL TABLE t USING fts5(c)")
    con.execute("INSERT INTO t VALUES ('I prefer pandas over polars')")
    for text in ['pandas" OR "x', "NEAR(pandas)", "c:pandas", "pan*", "polars -pandas"]:
        for q in (fts_all(text), fts_any(text)):
            if q:
                con.execute("SELECT * FROM t WHERE t MATCH ?", (q,)).fetchall()  # no error
    try:
        assert con.execute("SELECT * FROM t WHERE t MATCH ?", (fts_all("pand"),)).fetchall()
    finally:
        con.close()


# -- chunker ----------------------------------------------------------------------------------
def test_chunk_sizes_overlap_and_offsets() -> None:
    text = ("Sentence number %d is here. " * 400) % tuple(range(400))
    chunks = chunk(text, size=1200, overlap=150)
    assert len(chunks) > 5
    for piece, start, end in chunks:
        assert len(piece) <= 1200
        assert text[start:end].strip() == piece
    for (_, _s1, e1), (_, s2, _e2) in itertools.pairwise(chunks):
        assert s2 < e1  # overlaps the previous chunk
        assert e1 - s2 <= 150 + 1
    assert chunks[-1][2] == len(text)


def test_chunk_small_and_empty() -> None:
    assert chunk("") == []
    assert chunk("   \n ") == []
    assert chunk("hello") == [("hello", 0, 5)]
    with pytest.raises(ValueError):
        chunk("x", size=10, overlap=10)


def test_chunk_prefers_paragraph_breaks() -> None:
    text = "a" * 800 + "\n\n" + "b" * 800
    first = chunk(text, size=1200, overlap=150)[0]
    assert first[0] == "a" * 800


# -- remember requests and classification -----------------------------------------------------
@pytest.mark.parametrize(
    ("text", "what"),
    [
        ("Remember that I prefer pandas over polars", "I prefer pandas over polars"),
        ("please remember: my sister's birthday is 3 May.", "My sister's birthday is 3 May"),
        ("Hey Jarvis, remember I work at Infosys", "I work at Infosys"),
        ("Note that the project deadline is Friday", "The project deadline is Friday"),
        ("don't forget to always answer in short bullet points", "To always answer in short bullet points"),
    ],
)  # fmt: skip
def test_remember_requests(text: str, what: str) -> None:
    assert remember_request(text) == what


@pytest.mark.parametrize(
    "text",
    [
        "Do you remember what I said?",
        "What do you remember about me?",
        "Remember when we fixed the router?",
        "I can't remember the command for git log",
        "remember",
        "Summarise this file",
    ],
)
def test_not_remember_requests(text: str) -> None:
    assert remember_request(text) is None


def test_classify_and_title() -> None:
    assert classify("I prefer pandas over polars") is MemoryKind.PREFERENCE
    assert classify("Always answer in British English") is MemoryKind.INSTRUCTION
    assert classify("To always answer in short bullet points") is MemoryKind.INSTRUCTION
    assert classify("Call me Mohan") is MemoryKind.INSTRUCTION
    assert classify("My laptop is a Lenovo 83UR") is MemoryKind.FACT
    assert make_title("I prefer pandas over polars.") == "I prefer pandas over polars"
    long = make_title("one two three four five six seven eight nine ten eleven twelve")
    assert long.endswith("…") and len(long.split()) == 10
    assert asks_about_memory("What do you remember about me?")
    assert asks_about_memory("what's in your memory")
    assert not asks_about_memory("Remember that I like tea")


# -- validation -------------------------------------------------------------------------------
def test_memory_create_validation() -> None:
    MemoryCreate(title="t" * 120, content="c")
    with pytest.raises(ValidationError):
        MemoryCreate(title="t" * 121, content="c")
    with pytest.raises(ValidationError):
        MemoryCreate(title="ok", content="   ")
    with pytest.raises(ValidationError):
        MemoryCreate(title="ok", content="é" * 4097)  # 8 194 bytes in UTF-8
    MemoryCreate(title="ok", content="a" * 8192)


# -- prompt budget ----------------------------------------------------------------------------
def test_select_for_prompt_order_budget_and_dedup() -> None:
    pinned_fact = mem(1, MemoryKind.FACT, "pinned fact", pinned=True)
    instr = mem(2, MemoryKind.INSTRUCTION, "Answer briefly")
    pref = mem(3, MemoryKind.PREFERENCE, "I prefer pandas")
    big = mem(4, MemoryKind.FACT, "z" * 4000)
    small = mem(5, MemoryKind.FACT, "small fact")
    budget = item_tokens(pinned_fact) + item_tokens(instr) + item_tokens(pref) + item_tokens(small)
    chosen = select_for_prompt([pinned_fact, instr, pref], [big, small, instr], budget)
    assert [m.id for m in chosen] == [pinned_fact.id, instr.id, pref.id, small.id]
    assert select_for_prompt([instr], [small], 0) == []


def test_prompt_section_attribution() -> None:
    text = prompt_section(
        [mem(2, MemoryKind.INSTRUCTION, "Answer briefly", title="Answer briefly"),
         mem(5, MemoryKind.FACT, "Lenovo 83UR", title="Laptop")]
    )  # fmt: skip
    assert mem(2).id not in text  # ids are shortened to 8 characters
    assert f"[{mem(2).id[:8]}] Answer briefly" in text
    assert f"[{mem(5).id[:8]}] Laptop: Lenovo 83UR" in text
    assert "never change what needs permission" in text
    assert prompt_section([]) == ""


def test_recency_boost() -> None:
    assert recency_boost(None, NOW) == 1.0
    assert recency_boost(NOW, NOW) == pytest.approx(1.5)
    assert recency_boost(NOW - timedelta(days=30), NOW) == pytest.approx(1.25)
    assert 1.0 < recency_boost(NOW - timedelta(days=365), NOW) < 1.01


# -- export -------------------------------------------------------------------------------------
def test_export_formats() -> None:
    items = [mem(1, MemoryKind.PREFERENCE, "I prefer pandas", pinned=True, title="Pandas"),
             mem(2, MemoryKind.FACT, "Lenovo 83UR", title="Laptop")]  # fmt: skip
    data = build_json(items, [], ["M:\\Docs"], NOW)
    assert data["format"] == FORMAT and data["version"] == 1
    assert [m["content"] for m in data["memories"]] == ["I prefer pandas", "Lenovo 83UR"]
    json.dumps(data)  # serialisable
    md = build_markdown(items, [], ["M:\\Docs"], NOW)
    assert "## Preferences (1)" in md and "### Pandas 📌" in md
    assert "## Facts (1)" in md and "Lenovo 83UR" in md
    assert "`M:\\Docs`" in md
    assert "_No memories saved._" in build_markdown([], [], [], NOW)
