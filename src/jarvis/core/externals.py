"""Locate external executables and their versions (docs/07 §4).

This is the single place that resolves Git, Ollama, FFmpeg and other external tools.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from jarvis.contracts.errors import JarvisError
from jarvis.core.procs import ProcessSupervisor

log = logging.getLogger(__name__)


class ExternalInfo(BaseModel):
    name: str
    found: bool
    path: str | None = None
    version: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class ExternalSpec:
    name: str
    executable: str
    version_args: tuple[str, ...]
    version_regex: str
    known_locations: tuple[str, ...] = ()


def _env_path(*parts: str) -> str:
    return str(Path(*parts))


def _winget_package(*parts: str) -> str:
    """A pattern inside winget's portable-package folder (versioned folder names)."""
    return _env_path(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages", *parts)


def _glob(pattern: str) -> list[str]:
    """Matches of a pattern with wildcards in any folder level, newest version name first."""
    parts = Path(pattern).parts
    i = next((n for n, part in enumerate(parts) if "*" in part), len(parts))
    base = Path(*parts[:i])
    if i == len(parts) or not base.is_dir():
        return []
    return sorted((str(m) for m in base.glob(str(Path(*parts[i:])))), reverse=True)


SPECS: dict[str, ExternalSpec] = {
    "git": ExternalSpec(
        "git",
        "git",
        ("--version",),
        r"git version (\S+)",
        (_env_path("C:/Program Files/Git/cmd/git.exe"),),
    ),
    "ollama": ExternalSpec(
        "ollama",
        "ollama",
        ("--version",),
        r"version(?: is)? (\S+)",
        (_env_path(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe"),),
    ),
    "ffmpeg": ExternalSpec(
        "ffmpeg",
        "ffmpeg",
        ("-version",),
        r"ffmpeg version (\S+)",
        (
            _env_path(
                os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "ffmpeg.exe"
            ),
            # winget's portable install (aliases are not always created as links)
            _winget_package("Gyan.FFmpeg*", "ffmpeg-*", "bin", "ffmpeg.exe"),
        ),
    ),
    "ffprobe": ExternalSpec(
        "ffprobe",
        "ffprobe",
        ("-version",),
        r"ffprobe version (\S+)",
        (
            _env_path(
                os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "ffprobe.exe"
            ),
            _winget_package("Gyan.FFmpeg*", "ffmpeg-*", "bin", "ffprobe.exe"),
        ),
    ),
}


class ExternalsRegistry:
    def __init__(
        self,
        procs: ProcessSupervisor,
        overrides: dict[str, str] | None = None,
        specs: dict[str, ExternalSpec] | None = None,
    ) -> None:
        self._procs = procs
        self._overrides = {k: v for k, v in (overrides or {}).items() if v}
        self._specs = specs or SPECS
        self._cache: dict[str, ExternalInfo] = {}
        self._lock = asyncio.Lock()

    def locate(self, name: str) -> str | None:
        spec = self._specs[name]
        override = self._overrides.get(name)
        if override:
            return override if Path(override).is_file() else None
        found = shutil.which(spec.executable)
        if found:
            return found
        for loc in spec.known_locations:
            if not loc:
                continue
            if "*" in loc:  # newest match of a glob (e.g. a versioned winget folder)
                matches = _glob(loc)
                if matches and Path(matches[0]).is_file():
                    return matches[0]
            elif Path(loc).is_file():
                return loc
        return None

    async def detect(self, name: str, *, refresh: bool = False) -> ExternalInfo:
        if name not in self._specs:
            raise KeyError(name)
        async with self._lock:
            if not refresh and name in self._cache:
                return self._cache[name]
            info = await self._probe(name)
            self._cache[name] = info
            return info

    async def detect_all(self, *, refresh: bool = False) -> dict[str, ExternalInfo]:
        return {name: await self.detect(name, refresh=refresh) for name in self._specs}

    async def _probe(self, name: str) -> ExternalInfo:
        spec = self._specs[name]
        path = self.locate(name)
        if path is None:
            return ExternalInfo(name=name, found=False, error="not installed or not on PATH")
        try:
            result = await self._procs.run(
                [path, *spec.version_args], timeout=15.0, priority="normal"
            )
        except JarvisError as exc:
            return ExternalInfo(name=name, found=False, path=path, error=exc.info.message)
        text = f"{result.stdout}\n{result.stderr}"
        match = re.search(spec.version_regex, text)
        if result.returncode != 0 and not match:
            return ExternalInfo(
                name=name, found=True, path=path, error=f"version check exited {result.returncode}"
            )
        return ExternalInfo(
            name=name, found=True, path=path, version=match.group(1) if match else None
        )
