from __future__ import annotations

import asyncio
import shutil
import sqlite3
from pathlib import Path

import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.data import migrate
from jarvis.data.db import Database

pytestmark = pytest.mark.integration


def _tables(db_path: Path) -> set[str]:
    conn = sqlite3.connect(db_path)
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


NEXT = len(migrate.discover()) + 1  # first version number not used by a real migration
LATEST = NEXT - 1


def _copy_migrations(tmp: Path) -> Path:
    target = tmp / "migs"
    shutil.copytree(migrate.MIGRATIONS_DIR, target)
    return target


def test_fresh_database_reaches_latest(tmp_path: Path) -> None:
    db = tmp_path / "j.db"
    report = migrate.migrate(db, tmp_path / "backups")
    latest = len(migrate.discover())
    assert report.applied == list(range(1, latest + 1))
    assert migrate.current_version(db) == latest
    assert {"tasks", "task_events", "schema_migrations"} <= _tables(db)
    assert report.backup is None  # nothing to back up for a brand-new DB
    conn = sqlite3.connect(db)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    conn.close()


def test_rerun_is_noop(tmp_path: Path) -> None:
    db = tmp_path / "j.db"
    migrate.migrate(db, tmp_path / "backups")
    report = migrate.migrate(db, tmp_path / "backups")
    assert report.applied == []
    assert not (tmp_path / "backups").exists() or not any((tmp_path / "backups").iterdir())


def test_new_migration_takes_backup(tmp_path: Path) -> None:
    migs = _copy_migrations(tmp_path)
    db = tmp_path / "j.db"
    migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    (migs / f"{NEXT:04d}_extra.sql").write_text("CREATE TABLE extra (id INTEGER PRIMARY KEY);")
    report = migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    assert report.applied == [NEXT]
    assert report.backup is not None and report.backup.exists()
    assert "extra" in _tables(db)
    assert "extra" not in _tables(report.backup)


def test_failed_migration_restores_previous_state(tmp_path: Path) -> None:
    migs = _copy_migrations(tmp_path)
    db = tmp_path / "j.db"
    migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO tasks(id, kind, title, status, requested_by, created_at)"
        " VALUES ('t1','k','keep me','succeeded','user','2026-01-01T00:00:00.000Z')"
    )
    conn.commit()
    conn.close()
    (migs / f"{NEXT:04d}_ok.sql").write_text("CREATE TABLE ok_table (id INTEGER);")
    (migs / f"{NEXT + 1:04d}_broken.sql").write_text(
        "CREATE TABLE broken (id INTEGER); SELEC nonsense;"
    )
    with pytest.raises(JarvisError) as err:
        migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    assert err.value.code is ErrorCode.INTERNAL
    assert migrate.current_version(db) == LATEST
    tables = _tables(db)
    assert "ok_table" not in tables and "broken" not in tables
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT title FROM tasks").fetchone()[0] == "keep me"
    conn.close()


def test_failed_migration_on_fresh_db_removes_file(tmp_path: Path) -> None:
    migs = tmp_path / "migs"
    migs.mkdir()
    (migs / "0001_broken.sql").write_text("CREATE TABLE x(id); THIS IS NOT SQL;")
    db = tmp_path / "j.db"
    with pytest.raises(JarvisError):
        migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    assert not db.exists()


def test_modified_history_is_refused(tmp_path: Path) -> None:
    migs = _copy_migrations(tmp_path)
    db = tmp_path / "j.db"
    migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    first = sorted(migs.glob("0001_*.sql"))[0]
    first.write_text(first.read_text() + "\n-- edited\n")
    with pytest.raises(JarvisError) as err:
        migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    assert err.value.code is ErrorCode.CONFLICT
    assert db.exists()


def test_database_newer_than_build_is_refused(tmp_path: Path) -> None:
    migs = _copy_migrations(tmp_path)
    (migs / f"{NEXT:04d}_future.sql").write_text("CREATE TABLE future (id INTEGER);")
    db = tmp_path / "j.db"
    migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    (migs / f"{NEXT:04d}_future.sql").unlink()
    with pytest.raises(JarvisError) as err:
        migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    assert err.value.code is ErrorCode.CONFLICT


@pytest.mark.parametrize("names", [["0001_a.sql", "0003_b.sql"], ["1_bad.sql"], ["0001_Bad.sql"]])
def test_invalid_migration_sets_rejected(tmp_path: Path, names: list[str]) -> None:
    for n in names:
        (tmp_path / n).write_text("SELECT 1;")
    with pytest.raises(JarvisError):
        migrate.discover(tmp_path)


def test_backups_are_pruned(tmp_path: Path) -> None:
    migs = _copy_migrations(tmp_path)
    db = tmp_path / "j.db"
    migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    for v in range(NEXT, NEXT + 8):
        (migs / f"{v:04d}_m{v}.sql").write_text(f"CREATE TABLE t{v} (id INTEGER);")
        migrate.migrate(db, tmp_path / "backups", migrate.discover(migs))
    assert len(list((tmp_path / "backups").glob("*.db"))) == migrate.KEEP_BACKUPS


async def test_transaction_rollback_and_serialisation(tmp_path: Path) -> None:
    path = tmp_path / "j.db"
    migrate.migrate(path, tmp_path / "b")
    db = Database(path)
    await db.open()
    try:
        await db.execute("CREATE TABLE counter (n INTEGER)")
        await db.execute("INSERT INTO counter VALUES (0)")

        with pytest.raises(RuntimeError):
            async with db.transaction() as tx:
                await tx.execute("UPDATE counter SET n = 99")
                raise RuntimeError("abort")
        assert (await db.fetchone("SELECT n FROM counter"))[0] == 0

        async def incr() -> None:
            async with db.transaction() as tx:
                n = (await tx.fetchone("SELECT n FROM counter"))[0]
                await asyncio.sleep(0)
                await tx.execute("UPDATE counter SET n = ?", (n + 1,))

        await asyncio.gather(*(incr() for _ in range(50)))
        assert (await db.fetchone("SELECT n FROM counter"))[0] == 50
    finally:
        await db.close()


async def test_closed_database_reports_unavailable(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.db")
    with pytest.raises(JarvisError) as err:
        await db.execute("SELECT 1")
    assert err.value.code is ErrorCode.UNAVAILABLE


def test_unclosed_database_does_not_block_process_exit(tmp_path: Path) -> None:
    """Regression: aiosqlite's worker thread is non-daemon by default, so a connection left
    open (e.g. shutdown cut short) kept the whole process alive forever."""
    import subprocess
    import sys

    script = tmp_path / "leak.py"
    script.write_text(
        "import asyncio, sys\n"
        "from pathlib import Path\n"
        "from jarvis.data.db import Database\n"
        "KEEP = []  # still referenced at interpreter exit, like a live service object\n"
        "async def main():\n"
        "    db = Database(Path(sys.argv[1]))\n"
        "    KEEP.append(db)\n"
        "    await db.open()\n"
        "    await db.execute('SELECT 1')\n"
        "    print('opened', flush=True)\n"
        "asyncio.run(main())\n",  # deliberately never closes the database
        encoding="utf-8",
    )
    res = subprocess.run(
        [sys.executable, str(script), str(tmp_path / "x.db")],
        capture_output=True,
        text=True,
        timeout=20,  # TimeoutExpired here = the process could not exit
        check=False,
    )
    assert "opened" in res.stdout
