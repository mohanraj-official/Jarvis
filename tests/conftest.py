"""Shared fixtures. Tests never touch the real data folder: every test that needs
paths gets an isolated ``JARVIS_HOME`` under pytest's tmp_path."""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths, resolve_paths
from jarvis.data import migrate
from jarvis.data.db import Database
from jarvis.data.repos.tasks import TaskRepository
from jarvis.tasks.manager import TaskManager

REPO_ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable


@pytest.fixture(autouse=True, scope="session")
def _log_everything():
    """Run every log call for real (DEBUG) so mistakes in log statements — e.g. a reserved
    LogRecord key in ``extra`` — fail tests instead of crashing the app."""
    import logging

    logger = logging.getLogger("jarvis")
    old = logger.level
    logger.setLevel(logging.DEBUG)
    yield
    logger.setLevel(old)


@pytest.fixture
def paths(tmp_path: Path) -> AppPaths:
    return resolve_paths({"JARVIS_HOME": str(tmp_path / "home")}).ensure()


@pytest.fixture
def child_env(tmp_path: Path) -> dict[str, str]:
    """Environment for subprocess tests: isolated JARVIS_HOME."""
    env = dict(os.environ)
    env["JARVIS_HOME"] = str(tmp_path / "home")
    env["PYTHONUTF8"] = "1"
    return env


@pytest.fixture
def bus() -> EventBus:
    return EventBus()


@pytest.fixture
async def db(paths: AppPaths) -> AsyncIterator[Database]:
    migrate.migrate(paths.database_file, paths.backups)
    database = Database(paths.database_file)
    await database.open()
    yield database
    await database.close()


@pytest.fixture
async def manager(bus: EventBus, db: Database) -> AsyncIterator[TaskManager]:
    mgr = TaskManager(bus, TaskRepository(db), cancel_grace_s=1.0)
    await mgr.start()
    yield mgr
    await mgr.shutdown(grace=2.0)


@pytest.fixture
async def memory_manager(bus: EventBus) -> AsyncIterator[TaskManager]:
    """Task manager without persistence (pure in-memory logic tests)."""
    mgr = TaskManager(bus, None, cancel_grace_s=1.0)
    await mgr.start()
    yield mgr
    await mgr.shutdown(grace=2.0)
