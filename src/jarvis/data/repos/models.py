"""Persistence for the ``models`` table (installed models, benchmark results)."""

from __future__ import annotations

import json
from typing import Any

from jarvis.contracts.llm import BenchmarkResult
from jarvis.core.clock import to_iso, utc_now
from jarvis.core.ids import new_id
from jarvis.data.db import Database


class ModelRepository:
    def __init__(self, db: Database, provider: str = "ollama") -> None:
        self.db = db
        self.provider = provider

    async def upsert_installed(
        self,
        name: str,
        *,
        size_bytes: int | None,
        ram_required_mb: int | None,
        license_: str | None,
        profile: str | None,
        catalog_id: str | None,
    ) -> None:
        await self.db.execute(
            "INSERT INTO models(id, provider, name, catalog_id, size_bytes, ram_required_mb,"
            " license, profile, installed_at) VALUES (?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(provider, name) DO UPDATE SET"
            " size_bytes=COALESCE(excluded.size_bytes, size_bytes),"
            " catalog_id=COALESCE(excluded.catalog_id, catalog_id),"
            " ram_required_mb=COALESCE(excluded.ram_required_mb, ram_required_mb),"
            " license=COALESCE(excluded.license, license),"
            " profile=COALESCE(excluded.profile, profile)",
            (
                new_id(), self.provider, name, catalog_id, size_bytes, ram_required_mb,
                license_, profile, to_iso(utc_now()),
            ),
        )  # fmt: skip

    async def set_benchmark(self, name: str, result: BenchmarkResult) -> None:
        await self.db.execute(
            "UPDATE models SET benchmark_json=? WHERE provider=? AND name=?",
            (result.model_dump_json(), self.provider, name),
        )

    async def touch(self, name: str) -> None:
        await self.db.execute(
            "UPDATE models SET last_used_at=? WHERE provider=? AND name=?",
            (to_iso(utc_now()), self.provider, name),
        )

    async def delete(self, name: str) -> None:
        await self.db.execute(
            "DELETE FROM models WHERE provider=? AND name=?", (self.provider, name)
        )

    async def all(self) -> dict[str, dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT name, catalog_id, size_bytes, ram_required_mb, license, profile, installed_at,"
            " last_used_at, benchmark_json FROM models WHERE provider=?",
            (self.provider,),
        )
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            item = dict(r)
            bench = item.pop("benchmark_json")
            item["benchmark"] = BenchmarkResult.model_validate(json.loads(bench)) if bench else None
            out[r["name"]] = item
        return out
