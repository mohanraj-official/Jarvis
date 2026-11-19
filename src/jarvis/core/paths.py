"""Single source of truth for filesystem locations (FR-FND-003, docs/08 §7).

Resolution order for the data root:
1. ``JARVIS_HOME`` environment variable.
2. Development checkout: the repository root (folder containing JARVIS's ``pyproject.toml``).
3. Installed/frozen build: ``%LOCALAPPDATA%\\JARVIS``.

``resources`` is where version-controlled defaults live (``config/``, ``assets/``): the repo
root in development, the bundle directory in frozen builds.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict

_PACKAGE_DIR = Path(__file__).resolve().parent.parent  # .../src/jarvis


class AppPaths(BaseModel):
    model_config = ConfigDict(frozen=True)

    mode: str  # "dev" | "installed" | "override"
    root: Path
    data: Path
    logs: Path
    models: Path
    temp: Path
    backups: Path
    resources: Path

    @property
    def config(self) -> Path:
        return self.resources / "config"

    @property
    def assets(self) -> Path:
        return self.resources / "assets"

    @property
    def settings_file(self) -> Path:
        return self.data / "settings.toml"

    @property
    def database_file(self) -> Path:
        return self.data / "jarvis.db"

    @property
    def log_file(self) -> Path:
        return self.logs / "jarvis.log"

    def ensure(self) -> AppPaths:
        for p in (self.data, self.logs, self.models, self.temp, self.backups):
            p.mkdir(parents=True, exist_ok=True)
        return self


def find_repo_root(start: Path = _PACKAGE_DIR) -> Path | None:
    """Return the JARVIS repository root if running from a source checkout."""
    for candidate in (start, *start.parents):
        pyproject = candidate / "pyproject.toml"
        if pyproject.is_file():
            try:
                text = pyproject.read_text(encoding="utf-8")
            except OSError:
                return None
            return candidate if 'name = "jarvis"' in text else None
    return None


def _layout(mode: str, root: Path, resources: Path) -> AppPaths:
    return AppPaths(
        mode=mode,
        root=root,
        data=root / "data",
        logs=root / "logs",
        models=root / "models",
        temp=root / "data" / "tmp",
        backups=root / "data" / "backups",
        resources=resources,
    )


def resolve_paths(
    env: Mapping[str, str] | None = None,
    *,
    frozen: bool | None = None,
) -> AppPaths:
    env = os.environ if env is None else env
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen

    if frozen:
        resources = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        repo = None
    else:
        repo = find_repo_root()
        resources = repo if repo is not None else _PACKAGE_DIR

    override = env.get("JARVIS_HOME")
    if override:
        return _layout("override", Path(override).expanduser().resolve(), resources)
    if repo is not None:
        return _layout("dev", repo, resources)
    local = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return _layout("installed", Path(local) / "JARVIS", resources)
