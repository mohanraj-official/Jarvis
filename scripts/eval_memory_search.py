"""ADR-009 evaluation harness: is keyword (FTS5) search good enough, or is semantic search
(a local embedding model) worth adding?

It runs a query set against JARVIS search and reports recall@5: the share of queries whose
expected item is among the first five results. ADR-009 adds semantic search only if a set of at
least 50 real queries from the owner's own data shows FTS recall is not good enough
(threshold: recall@5 < 0.80).

The real database is never modified: it is copied to a temporary folder first.

Query file (JSON, written by the owner):
    [{"query": "which dataframe library do I like", "expect": ["pandas"]}, ...]
A result matches when any ``expect`` string occurs (case-insensitively) in its title, text or
file path, or equals its id.

Usage:
    uv run python scripts/eval_memory_search.py --queries my_queries.json   # owner data
    uv run python scripts/eval_memory_search.py --self-test                # harness check only
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

THRESHOLD = 0.80
MIN_REAL_QUERIES = 50

# A synthetic set that checks the harness itself (not evidence for ADR-009): paraphrased
# questions are where keyword search is expected to miss.
SELF_TEST_MEMORIES = [
    ("preference", "Pandas", "I prefer pandas over polars for dataframes"),
    ("fact", "Laptop", "My laptop is a Lenovo 83UR with 16 GB RAM"),
    ("fact", "Sister", "My sister Priya's birthday is on 3 May"),
    ("instruction", "Brief", "Always answer in at most three sentences"),
    ("fact", "Job", "I work at Infosys as a data analyst"),
    ("note", "Wi-Fi", "The router is in the study, password on the sticker"),
    ("fact", "Bike", "I ride a blue Hercules bicycle"),
    ("preference", "Tea", "I like masala tea without sugar"),
    ("fact", "Home", "I live in Chennai near Adyar"),
    ("note", "Thesis", "Thesis chapter 3 is about zebrafish behaviour"),
]
SELF_TEST_QUERIES = [
    ("which dataframe library do I prefer", "pandas"),
    ("pandas or polars", "pandas"),
    ("what computer do I have", "Lenovo"),
    ("lenovo ram", "Lenovo"),
    ("when is Priya's birthday", "Priya"),
    ("my sister", "Priya"),
    ("how long should answers be", "three sentences"),
    ("where do I work", "Infosys"),
    ("infosys", "Infosys"),
    ("where is the router", "router"),
    ("wifi password", "router"),
    ("what bicycle do I ride", "Hercules"),
    ("how do I take my tea", "masala"),
    ("which city do I live in", "Chennai"),
    ("chennai", "Chennai"),
    ("what is my thesis about", "zebrafish"),
    ("fish research chapter", "zebrafish"),
    ("my job title", "analyst"),
    ("hot drink I like", "masala"),
    ("my two-wheeler", "Hercules"),
]


async def run(db_file: Path, queries: list[dict[str, Any]], k: int = 5) -> dict[str, Any]:
    from jarvis.core.config import SettingsStore
    from jarvis.core.events import EventBus
    from jarvis.data import migrate
    from jarvis.data.db import Database
    from jarvis.data.repos.documents import DocumentRepository
    from jarvis.memory.indexer import DocumentIndexer
    from jarvis.memory.service import MemoryService
    from jarvis.tasks.manager import TaskManager

    await asyncio.to_thread(migrate.migrate, db_file, db_file.parent / "backups")
    db = Database(db_file)
    await db.open()
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    store = SettingsStore(db_file.parent / "settings.toml")
    store.load()
    svc = MemoryService(
        db, bus, store, DocumentIndexer(DocumentRepository(db), TaskManager(bus), bus, None)
    )
    rows = []
    hits_at_k = 0
    try:
        for q in queries:
            expect = [e.lower() for e in q["expect"]]
            results = await svc.search(q["query"], limit=k)
            rank = None
            for i, h in enumerate(results, start=1):
                hay = f"{h.title} {h.snippet} {h.path or ''}".lower()
                if any(e in hay or e == h.id.lower() for e in expect):
                    rank = i
                    break
            hits_at_k += rank is not None
            rows.append({"query": q["query"], "rank": rank, "results": len(results)})
    finally:
        await db.close()
    n = len(queries)
    return {
        "queries": n,
        "recall_at_k": round(hits_at_k / n, 3) if n else 0.0,
        "k": k,
        "rows": rows,
    }


async def self_test(tmp: Path) -> dict[str, Any]:
    from jarvis.contracts.memory import MemoryKind, MemorySource
    from jarvis.data import migrate
    from jarvis.data.db import Database
    from jarvis.data.repos.memories import MemoryRepository

    db_file = tmp / "jarvis.db"
    await asyncio.to_thread(migrate.migrate, db_file, tmp / "backups")
    db = Database(db_file)
    await db.open()
    repo = MemoryRepository(db)
    for kind, title, content in SELF_TEST_MEMORIES:
        await repo.add(
            kind=MemoryKind(kind), title=title, content=content, source=MemorySource.USER
        )
    await db.close()
    return await run(db_file, [{"query": q, "expect": [e]} for q, e in SELF_TEST_QUERIES])


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--queries", type=Path, help="JSON query file (owner data)")
    ap.add_argument("--db", type=Path, help="database to copy (default: the JARVIS data folder)")
    ap.add_argument("--self-test", action="store_true", help="check the harness on synthetic data")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-eval-"))
    try:
        if args.self_test:
            report = asyncio.run(self_test(tmp))
            kind = "SELF-TEST (synthetic, not evidence for ADR-009)"
        else:
            if not args.queries:
                ap.error("--queries is required (or use --self-test)")
            queries = json.loads(args.queries.read_text(encoding="utf-8"))
            if args.db:
                src = args.db
            else:
                from jarvis.core.paths import resolve_paths

                src = resolve_paths().database_file
            if not src.exists():
                print(f"No database at {src}", file=sys.stderr)
                return 2
            shutil.copy2(src, tmp / "jarvis.db")
            report = asyncio.run(run(tmp / "jarvis.db", queries))
            kind = "OWNER DATA"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for r in report["rows"]:
            mark = f"#{r['rank']}" if r["rank"] else "miss"
            print(f"  {mark:>5}  {r['query']}")
    n, recall = report["queries"], report["recall_at_k"]
    print(f"\n{kind}: {n} queries, recall@{report['k']} = {recall:.2f} (threshold {THRESHOLD:.2f})")
    if kind == "OWNER DATA":
        if n < MIN_REAL_QUERIES:
            print(f"Not enough queries for an ADR-009 decision (need at least {MIN_REAL_QUERIES}).")
        elif recall < THRESHOLD:
            print(
                "FTS recall is below the threshold: propose semantic search to the owner "
                "(model size, RAM and licence first)."
            )
        else:
            print("FTS recall is sufficient: keep keyword search (no embedding model).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
