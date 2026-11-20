"""Privacy checks (NFR-PRV-001, NFR-PRV-004; prompt 16 §15):
- no telemetry: every network address in the code or configuration is a known, user-initiated
  destination (local servers, search engines, the optional GitHub API, model and asset downloads);
- data locality: every folder JARVIS writes to lives under its data root.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from jarvis.core.paths import resolve_paths

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]
URL = re.compile(r"https?://([A-Za-z0-9.\-]+)")
ALLOWED = {
    "127.0.0.1", "localhost",  # Ollama and ComfyUI on this PC
    "www.bing.com", "html.duckduckgo.com",  # web search the user asks for (Phase 7)
    "api.github.com",  # optional, only with the user's own token (Phase 11)
    "www.w3.org",  # XML namespace identifier, never contacted
    "huggingface.co", "github.com",  # pinned model/asset downloads, approved per download
}  # fmt: skip
TELEMETRY = re.compile(
    r"\b(sentry|telemetry|analytics|mixpanel|segment\.io|amplitude|posthog|google-analytics|crashlytics|bugsnag|datadog)\b",
    re.I,
)


def test_no_unknown_network_destinations_in_code_or_config() -> None:
    hosts = {}
    for path in [*(REPO / "src" / "jarvis").rglob("*.py"), *(REPO / "config").glob("*.toml")]:
        for host in URL.findall(path.read_text(encoding="utf-8")):
            hosts.setdefault(host, path.name)
    unknown = {h: f for h, f in hosts.items() if h not in ALLOWED}
    assert not unknown, unknown


def test_no_telemetry_or_crash_reporting_code() -> None:
    hits = []
    for path in (REPO / "src" / "jarvis").rglob("*.py"):
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if TELEMETRY.search(line) and "no telemetry" not in line.lower():
                hits.append(f"{path.relative_to(REPO)}:{i}: {line.strip()[:80]}")
    assert not hits, hits


def test_all_data_folders_are_under_the_data_root(tmp_path: Path) -> None:
    paths = resolve_paths({"JARVIS_HOME": str(tmp_path / "home")}).ensure()
    root = paths.root.resolve()
    for p in (paths.data, paths.logs, paths.models, paths.temp, paths.backups, paths.database_file, paths.log_file,
              paths.settings_file):  # fmt: skip
        assert root in Path(p).resolve().parents or Path(p).resolve() == root, p
