from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "audit_environment.py"


def test_audit_writes_environment_json(child_env: dict[str, str]) -> None:
    t0 = time.monotonic()
    res = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        env=child_env,
        timeout=60,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    assert time.monotonic() - t0 < 30
    data = json.loads((Path(child_env["JARVIS_HOME"]) / "data" / "environment.json").read_text())
    for key in ("os", "cpu", "memory", "gpus", "npu", "disks", "python", "externals"):
        assert key in data
    assert data["cpu"]["threads"] >= 1
    assert data["memory"]["total_gb"] > 1
    assert data["python"]["version"].startswith("3.13")
    assert set(data["externals"]) == {"git", "ollama", "ffmpeg", "ffprobe"}
