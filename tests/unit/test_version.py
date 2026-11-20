"""The version shown by the app matches pyproject.toml and the latest CHANGELOG entry.

Phase 17 found the app still reporting 0.12.0 four phases later (nothing checked it)."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

import jarvis

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]


def test_version_is_the_same_everywhere() -> None:
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert jarvis.__version__ == project["version"]
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    latest = re.search(r"^### .*\(v(\d+\.\d+\.\d+)\)", changelog, re.M)
    assert latest and latest.group(1) == jarvis.__version__, (
        "add a CHANGELOG entry for this version (or bump __version__ and pyproject.toml)"
    )
