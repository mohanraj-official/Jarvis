"""NFR-PERF-010 (prompt 08 §14): unified search stays under 300 ms with 10 000 memories and
100 000 chat messages in the database; prompt-memory selection stays well under that."""

from __future__ import annotations

import asyncio
import random
import time

import pytest

from jarvis.core.clock import to_iso, utc_now
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.ids import new_id
from jarvis.data.db import Database
from jarvis.data.repos.documents import DocumentRepository
from jarvis.memory.indexer import DocumentIndexer
from jarvis.memory.service import MemoryService
from jarvis.tasks.manager import TaskManager

pytestmark = [pytest.mark.integration, pytest.mark.timing, pytest.mark.slow]

WORDS = [
    "pandas",
    "polars",
    "python",
    "laptop",
    "garden",
    "tomato",
    "passport",
    "trip",
    "goa",
    "hampi",
    "budget",
    "invoice",
    "thesis",
    "fish",
    "router",
    "wifi",
    "tea",
    "coffee",
    "meeting",
    "friday",
    "deadline",
    "lenovo",
    "battery",
    "chennai",
    "bus",
    "train",
    "ticket",
    "exam",
    "lecture",
    "notes",
    "chapter",
    "figure",
    "table",
    "result",
    "method",
    "sample",
    "river",
    "bridge",
    "market",
    "cricket",
    "movie",
]


def sentence(rng: random.Random, n: int = 14) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(n))


async def test_search_latency_with_10k_memories_and_100k_messages(paths, db: Database) -> None:
    rng = random.Random(8)
    now = to_iso(utc_now())
    async with db.transaction() as tx:
        await tx.executemany(
            "INSERT INTO memories(id, kind, title, content, source, pinned, created_at,"
            " updated_at) VALUES (?,?,?,?,'user',0,?,?)",
            [(new_id(), rng.choice(["fact", "note", "preference"]), sentence(rng, 4),
              sentence(rng), now, now) for _ in range(10_000)],
        )  # fmt: skip
        convs = [new_id() for _ in range(1000)]
        await tx.executemany(
            "INSERT INTO conversations(id, title, created_at, updated_at) VALUES (?,?,?,?)",
            [(c, sentence(rng, 3), now, now) for c in convs],
        )
        await tx.executemany(
            "INSERT INTO messages(id, conversation_id, role, content, created_at)"
            " VALUES (?,?,?,?,?)",
            [(new_id(), convs[i % 1000], "user" if i % 2 else "assistant", sentence(rng, 30), now)
             for i in range(100_000)],
        )  # fmt: skip
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    tasks = TaskManager(bus, None)
    store = SettingsStore(paths.settings_file)
    store.load()
    svc = MemoryService(db, bus, store, DocumentIndexer(DocumentRepository(db), tasks, bus, None))
    await svc.search("warm up")
    worst = 0.0
    for q in ("pandas laptop", "goa trip budget", "thesis chapter figure", "cricket", "tea"):
        t0 = time.perf_counter()
        hits = await svc.search(q, limit=20)
        worst = max(worst, time.perf_counter() - t0)
        assert hits
    worst_prompt = 0.0
    for q in ("Is my lenovo battery fine for the goa trip?", "What do you remember about me?"):
        t0 = time.perf_counter()
        await svc.relevant_for_prompt(q)
        worst_prompt = max(worst_prompt, time.perf_counter() - t0)
    print(
        f"worst search {worst * 1000:.0f} ms, worst prompt selection {worst_prompt * 1000:.0f} ms"
    )
    assert worst < 0.300
    assert worst_prompt < 0.150
