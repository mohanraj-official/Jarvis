"""Loads and validates ``config/model_catalog.toml`` and rates hardware fit."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from jarvis.contracts.llm import ProfileName

Fit = Literal["good", "slow", "too_large"]


class CatalogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tag: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*:[a-z0-9._-]+$")
    title: str
    profile: ProfileName
    params: str
    quant: str
    size_bytes: int = Field(gt=0)
    ram_mb: int = Field(gt=0)
    license: str
    license_kind: Literal["open", "custom", "non_commercial"]
    capabilities: list[str]
    notes: str = ""
    recommended: bool = False


class Catalog(BaseModel):
    catalog_version: str
    models: list[CatalogEntry]

    def get(self, tag: str) -> CatalogEntry | None:
        return next((m for m in self.models if m.tag == tag), None)

    def for_profile(self, profile: ProfileName) -> list[CatalogEntry]:
        return [m for m in self.models if m.profile == profile]


def load_catalog(path: Path) -> Catalog:
    catalog = Catalog.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    tags = [m.tag for m in catalog.models]
    if len(tags) != len(set(tags)):
        raise ValueError("duplicate tag in model catalog")
    return catalog


def hardware_fit(ram_mb: int, total_ram_mb: int) -> Fit:
    """good: comfortably fits next to everyday apps; slow: fits only with apps closed and
    runs noticeably slower; too_large: would not fit in memory alongside Windows."""
    if ram_mb <= total_ram_mb * 0.30:
        return "good"
    if ram_mb <= total_ram_mb * 0.50:
        return "slow"
    return "too_large"
