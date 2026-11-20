"""No secrets in logs or the database (prompt 16 §8.6, NFR-PRV-001/002): fake secrets are seeded
into log messages, log extras, exceptions, tool arguments and audit details; afterwards the log
file and the raw database bytes are searched for them. Content logging is off by default."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from jarvis.contracts.tools import ToolCall
from jarvis.core.capabilities import CapabilityRegistry
from jarvis.core.config import Settings
from jarvis.core.events import EventBus
from jarvis.core.logging import setup_logging, shutdown_logging
from jarvis.security.service import SecurityService
from jarvis.tasks.manager import TaskManager
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.limits import Limits
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.undo import UndoStore

pytestmark = pytest.mark.integration
SEEDS = {
    "github": "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "openai": "sk-" + "proj-9f8e7d6c5b4a39281706f5e4d3c2b1a0",
    "aws": "AKIA" + "IOSFODNN7EXAMPLE",
    "password": "Tr0ub4dor&3-horse",
    "bearer": "eyJhbGciOiJIUzI1NiJ9.c2VjcmV0LXRva2Vu.c2ln",
}


def test_content_logging_is_off_by_default() -> None:
    s = Settings()
    assert s.logging.level == "INFO" and s.logging.log_content is False


async def test_seeded_secrets_never_reach_logs_or_the_database(paths, db, tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "jarvis.log"
    setup_logging(log_file, "DEBUG", console=False)
    log = logging.getLogger("jarvis.test.secrets")
    try:
        log.warning("github token %s used", SEEDS["github"])
        log.info("calling api with api_key=%s", SEEDS["openai"])
        log.info("aws %s", SEEDS["aws"])
        log.info(
            "login",
            extra={
                "password": SEEDS["password"],
                "headers": {"Authorization": "Bearer " + SEEDS["bearer"]},
            },
        )
        try:
            raise RuntimeError(f"failed with token={SEEDS['github']}")
        except RuntimeError:
            log.exception("boom")

        bus = EventBus()
        tasks = TaskManager(bus, None)
        await tasks.start()
        sec = SecurityService(db, bus, paths)
        await sec.start()
        home = tmp_path / "userhome"
        home.mkdir()
        await sec.add_workspace(str(home), "read_write", "Home")
        reg = ToolRegistry(
            builtin_tools(Limits(), sec.guard.is_sensitive, undo=UndoStore(db), guard=sec.guard)
        )
        ex = ToolExecutor(reg, sec.permissions, sec.guard, sec.approvals, sec.audit, sec.calls, sec.grant_repo,
                          tasks, bus, CapabilityRegistry(), Limits())  # fmt: skip
        # tool arguments that carry secrets (a model pasting a key into a search, a path, a command)
        await ex.execute(
            ToolCall(
                tool="fs.search", args={"path": str(home), "pattern": f"token={SEEDS['github']}"}
            )
        )
        await ex.execute(
            ToolCall(tool="fs.stat", args={"path": str(home / f"password={SEEDS['password']}")})
        )
        await sec.audit.append(actor="test", action="probe", outcome="ok",
                               details={"api_key": SEEDS["openai"], "note": f"Bearer {SEEDS['bearer']}", "aws": SEEDS["aws"]})  # fmt: skip
        await tasks.shutdown()
    finally:
        shutdown_logging()
    text = log_file.read_text(encoding="utf-8")
    raw = b"".join(
        p.read_bytes()
        for p in Path(paths.database_file).parent.glob(Path(paths.database_file).name + "*")
    )
    leaks = [name for name, value in SEEDS.items() if value in text or value.encode() in raw]
    assert not leaks, f"secrets found: {leaks}"
    assert "[REDACTED]" in text
