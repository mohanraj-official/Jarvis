from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from jarvis.core.ids import new_id, new_trace_id
from jarvis.core.paths import find_repo_root, resolve_paths

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


def test_env_override_wins(tmp_path: Path) -> None:
    p = resolve_paths({"JARVIS_HOME": str(tmp_path)}, frozen=False)
    assert p.mode == "override"
    assert p.root == tmp_path.resolve()
    assert p.data == tmp_path.resolve() / "data"
    assert p.settings_file.name == "settings.toml"
    assert p.config == REPO / "config"  # defaults still come from the checkout


def test_dev_mode_detects_repo() -> None:
    p = resolve_paths({}, frozen=False)
    assert p.mode == "dev"
    assert p.root == REPO
    assert find_repo_root() == REPO


def test_installed_mode_uses_localappdata(tmp_path: Path) -> None:
    p = resolve_paths({"LOCALAPPDATA": str(tmp_path)}, frozen=True)
    assert p.mode == "installed"
    assert p.root == tmp_path / "JARVIS"
    assert p.logs == tmp_path / "JARVIS" / "logs"


def test_ensure_creates_folders(tmp_path: Path) -> None:
    p = resolve_paths({"JARVIS_HOME": str(tmp_path / "h")}, frozen=False).ensure()
    for d in (p.data, p.logs, p.models, p.temp, p.backups):
        assert d.is_dir()


def test_ids_are_uuid7_and_time_ordered() -> None:
    ids = [new_id() for _ in range(5000)]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)
    parsed = uuid.UUID(ids[0])
    assert parsed.version == 7
    assert parsed.variant == uuid.RFC_4122


def test_trace_id_shape() -> None:
    t = new_trace_id()
    assert len(t) == 12 and int(t, 16) >= 0
