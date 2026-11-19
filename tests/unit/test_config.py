from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from pydantic import ValidationError

from jarvis.core.config import Settings, SettingsStore

pytestmark = pytest.mark.unit


def test_first_load_writes_defaults(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.toml")
    s = store.load()
    assert s == Settings()
    assert (tmp_path / "settings.toml").exists()
    assert store.load_warning is None


def test_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    store = SettingsStore(path)
    store.load()
    store.update({"ui": {"theme": "light"}, "tasks": {"slots_io": 6}})
    fresh = SettingsStore(path).load()
    assert fresh.ui.theme == "light"
    assert fresh.tasks.slots_io == 6
    assert fresh.ui.hotkey_floating == "Ctrl+Alt+J"  # untouched keys keep defaults


@pytest.mark.parametrize(
    "content",
    [
        "this is = = not toml",
        '[ui]\ntheme = "purple"\n',
        "[unknown_section]\nx = 1\n",
        b"\xff\xfe\x00garbage",
    ],
)
def test_invalid_file_is_moved_aside(tmp_path: Path, content: str | bytes) -> None:
    path = tmp_path / "settings.toml"
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    store = SettingsStore(path)
    s = store.load()
    assert s == Settings()
    assert store.load_warning is not None and "Default settings are in use" in store.load_warning
    backups = list(tmp_path.glob("settings.toml.bak-*"))
    assert len(backups) == 1
    assert tomllib.loads(path.read_text(encoding="utf-8"))["version"] == 1


def test_invalid_update_rejected_and_file_unchanged(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    store = SettingsStore(path)
    store.load()
    before = path.read_text(encoding="utf-8")
    with pytest.raises(ValidationError):
        store.update({"tasks": {"slots_io": 999}})
    assert path.read_text(encoding="utf-8") == before


def test_listener_receives_changed_keys(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.toml")
    store.load()
    seen: list[set[str]] = []
    unsubscribe = store.subscribe(lambda _s, keys: seen.append(keys))
    store.update({"ui": {"theme": "light"}})
    store.update({"ui": {"theme": "light"}})  # no change -> no notification
    unsubscribe()
    store.update({"ui": {"theme": "dark"}})
    assert seen == [{"ui.theme"}]


def test_atomic_write_leaves_no_temp_files(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.toml")
    store.load()
    for i in range(5):
        store.update({"runtime": {"io_workers": i + 1}})
    assert sorted(p.name for p in tmp_path.iterdir()) == ["settings.toml"]
