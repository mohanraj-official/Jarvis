"""Voice model files (FR-VOI-003/004/006): manifest, status and verified download.

The manifest (``config/voice_assets.toml``) pins every URL to an immutable revision with its
size and, where published, its SHA-256. Downloads go to a ``.part`` file, are size- and
checksum-checked, and only then renamed into place; a mismatch deletes the file. Nothing is
downloaded unless the owner asked for it (Voice page button or ``scripts/voice_setup.py``).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from jarvis.contracts.errors import ErrorCode, JarvisError

log = logging.getLogger(__name__)

GROUPS = {
    "stt_en": "Speech recognition, English (base.en)",
    "stt_multi": "Speech recognition, Tamil and other languages (small)",
    "piper": "JARVIS voice (Piper, British English)",
    "wakeword": '"Hey Jarvis" wake word',
}


@dataclass(frozen=True)
class Asset:
    id: str
    group: str
    url: str
    dest: str
    size: int
    sha256: str
    licence: str


def load_manifest(path: Path, groups: dict[str, str] | None = None) -> list[Asset]:
    """``groups``: allowed group ids → titles (voice groups by default; images pass theirs)."""
    groups = GROUPS if groups is None else groups
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    for aid, a in data.get("assets", {}).items():
        if a["group"] not in groups:
            raise ValueError(f"{aid}: unknown group {a['group']!r}")
        if not str(a["url"]).startswith("https://"):
            raise ValueError(f"{aid}: only https downloads are allowed")
        dest = Path(a["dest"])
        if dest.is_absolute() or ".." in dest.parts:
            raise ValueError(f"{aid}: dest must stay inside the models folder")
        out.append(Asset(aid, a["group"], a["url"], a["dest"], int(a["size"]), a.get("sha256", ""),
                         a.get("licence", "")))  # fmt: skip
    return out


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class VoiceAssets:  # also used for image models (Phase 12)
    def __init__(
        self, manifest: list[Asset], root: Path, groups: dict[str, str] | None = None
    ) -> None:
        self.assets = manifest
        self.root = root  # <models>/voice (or <models>/image)
        self.groups = GROUPS if groups is None else groups

    def path(self, dest: str) -> Path:
        return self.root / dest

    def group_dir(self, group: str) -> Path | None:
        files = [a for a in self.assets if a.group == group]
        return self.path(files[0].dest).parent if files else None

    def installed(self, group: str) -> bool:
        files = [a for a in self.assets if a.group == group]
        return bool(files) and all(
            self.path(a.dest).is_file() and self.path(a.dest).stat().st_size == a.size
            for a in files
        )

    def group_size(self, group: str) -> int:
        return sum(a.size for a in self.assets if a.group == group)

    def status(self) -> dict[str, dict[str, object]]:
        return {
            g: {
                "title": self.groups[g],
                "installed": self.installed(g),
                "size": self.group_size(g),
                "licences": sorted({a.licence for a in self.assets if a.group == g}),
            }
            for g in self.groups
            if any(a.group == g for a in self.assets)
        }

    async def download(
        self,
        groups: list[str],
        progress: Callable[[float | None, str | None], None] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, str]:
        """Download missing files of ``groups``; returns {asset id: sha256}."""
        todo = [a for a in self.assets if a.group in groups and not self._ok(a)]
        total = sum(a.size for a in todo) or 1
        done = 0
        hashes: dict[str, str] = {}
        own = client is None
        client = client or httpx.AsyncClient(
            follow_redirects=True, timeout=httpx.Timeout(30.0, read=120.0),
            headers={"User-Agent": "JARVIS-local-assistant"},
        )  # fmt: skip
        try:
            for a in todo:
                label = f"Downloading {Path(a.dest).name}"

                def on_bytes(n: int, base: int = done, label: str = label) -> None:
                    if progress is not None:
                        progress((base + n) / total, label)

                hashes[a.id] = await self._fetch(a, client, on_bytes)
                done += a.size
        finally:
            if own:
                await client.aclose()
        return hashes

    def _ok(self, a: Asset) -> bool:
        p = self.path(a.dest)
        return p.is_file() and p.stat().st_size == a.size

    async def _fetch(self, a: Asset, client: httpx.AsyncClient, on_bytes) -> str:
        dest = self.path(a.dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        h = hashlib.sha256()
        n = 0
        try:
            async with client.stream("GET", a.url) as resp:
                if resp.status_code != 200:
                    raise JarvisError.of(
                        ErrorCode.UNAVAILABLE,
                        f"{Path(a.dest).name}: server answered {resp.status_code}.",
                    )
                with part.open("wb") as fh:
                    async for chunk in resp.aiter_bytes(1 << 20):
                        n += len(chunk)
                        if n > a.size:
                            raise JarvisError.of(
                                ErrorCode.VALIDATION,
                                f"{Path(a.dest).name} is larger than expected.",
                            )
                        h.update(chunk)
                        await asyncio.to_thread(fh.write, chunk)
                        on_bytes(n)
            digest = h.hexdigest()
            if n != a.size:
                raise JarvisError.of(
                    ErrorCode.VALIDATION, f"{Path(a.dest).name}: got {n} bytes, expected {a.size}."
                )
            if a.sha256 and digest != a.sha256:
                raise JarvisError.of(
                    ErrorCode.VALIDATION, f"{Path(a.dest).name}: checksum does not match; not used."
                )
            part.replace(dest)
            log.info("voice asset ready", extra={"asset": a.id, "sha256": digest})
            return digest
        except httpx.HTTPError as exc:
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE, f"Download failed: {type(exc).__name__}",
                hint="Check the internet connection and try again.",
            ) from None  # fmt: skip
        finally:
            if part.exists():
                part.unlink(missing_ok=True)
