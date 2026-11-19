"""Export everything JARVIS remembers (FR-MEM-007): JSON for machines, Markdown for people."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis import __version__
from jarvis.contracts.memory import KIND_LABEL, MemoryItem, MemoryKind, Project

FORMAT = "jarvis-memory-export"
FORMAT_VERSION = 1


def build_json(
    memories: list[MemoryItem], projects: list[Project], folders: list[str], now: datetime
) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "app_version": __version__,
        "exported_at": now.isoformat(),
        "memories": [m.model_dump(mode="json") for m in memories],
        "projects": [p.model_dump(mode="json") for p in projects],
        "indexed_folders": folders,
    }


def build_markdown(
    memories: list[MemoryItem], projects: list[Project], folders: list[str], now: datetime
) -> str:
    lines = [
        "# What JARVIS remembers",
        "",
        f"_Exported on {now:%d %B %Y %H:%M}. Everything below is stored only on this laptop._",
        "",
    ]
    for kind in MemoryKind:
        items = [m for m in memories if m.kind is kind]
        if not items:
            continue
        lines += [f"## {KIND_LABEL[kind]}s ({len(items)})", ""]
        for m in items:
            pin = " 📌" if m.pinned else ""
            lines.append(f"### {m.title}{pin}")
            lines.append("")
            lines.append(m.content)
            lines.append("")
            lines.append(
                f"<sub>Saved {m.created_at.astimezone():%d %b %Y} · "
                f"{'you' if m.source == 'user' else 'suggested by JARVIS, accepted by you'}"
                f" · id {m.id}</sub>"
            )
            lines.append("")
    if not memories:
        lines += ["_No memories saved._", ""]
    if projects:
        lines += ["## Projects", ""]
        for p in projects:
            lines.append(f"- **{p.name}**" + (f" — `{p.root_path}`" if p.root_path else ""))
            if p.description:
                lines.append(f"  {p.description}")
        lines.append("")
    if folders:
        lines += ["## Indexed folders", ""] + [f"- `{f}`" for f in folders] + [""]
    return "\n".join(lines).rstrip() + "\n"


def write_export(dest_dir: Path, data: dict[str, Any], markdown: str, now: datetime) -> list[Path]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = f"jarvis-memory-{now:%Y%m%d-%H%M%S}"
    jpath = dest_dir / f"{stem}.json"
    mpath = dest_dir / f"{stem}.md"
    jpath.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    mpath.write_text(markdown, encoding="utf-8")
    return [jpath, mpath]
