"""Forward-only SQL migrations (FR-FND-009, ADR-008, docs/10 §4).

Rules:
- Files ``NNNN_name.sql`` in ``jarvis/data/migrations``; versions start at 1 and are contiguous.
- Each file is applied in its own transaction together with its ``schema_migrations`` row.
- Applied files are verified by SHA-256; an edited history aborts startup (E_CONFLICT).
- Before applying pending migrations to an existing database, a consistent backup is taken
  with SQLite's backup API (last 5 kept). On failure the backup is restored; a database that
  was created by this run is removed so the next start begins cleanly.

Migrations run synchronously with the stdlib driver *before* :class:`Database` opens its
connection (call through ``asyncio.to_thread`` from async code).
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.clock import to_iso, utc_now

log = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
_NAME_RE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
KEEP_BACKUPS = 5


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path
    sql: str
    checksum: str


@dataclass
class MigrationReport:
    previous_version: int
    current_version: int
    applied: list[int] = field(default_factory=list)
    backup: Path | None = None


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    migrations: list[Migration] = []
    for path in sorted(directory.glob("*.sql")):
        m = _NAME_RE.match(path.name)
        if not m:
            raise JarvisError.of(ErrorCode.VALIDATION, f"Invalid migration file name: {path.name}")
        raw = path.read_bytes()
        migrations.append(
            Migration(
                version=int(m.group(1)),
                name=m.group(2),
                path=path,
                sql=raw.decode("utf-8"),
                checksum=hashlib.sha256(raw).hexdigest(),
            )
        )
    versions = [mg.version for mg in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise JarvisError.of(
            ErrorCode.VALIDATION, f"Migration versions must be contiguous from 1, got {versions}"
        )
    return migrations


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _applied(conn: sqlite3.Connection) -> dict[int, str]:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, name TEXT NOT NULL,"
        " checksum TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    return {v: c for v, c in conn.execute("SELECT version, checksum FROM schema_migrations")}


def _backup(conn: sqlite3.Connection, backups_dir: Path, version: int) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().strftime("%Y%m%dT%H%M%S%fZ")
    target = backups_dir / f"jarvis-{stamp}-v{version}.db"
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    old = sorted(backups_dir.glob("jarvis-*-v*.db"))
    for stale in old[:-KEEP_BACKUPS]:
        with contextlib.suppress(OSError):
            stale.unlink()
    return target


def _remove_db_files(db_path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        p = db_path.with_name(db_path.name + suffix)
        with contextlib.suppress(FileNotFoundError):
            p.unlink()


def _restore(db_path: Path, backup: Path) -> None:
    _remove_db_files(db_path)
    src = sqlite3.connect(backup)
    dst = sqlite3.connect(db_path)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()


def migrate(
    db_path: Path,
    backups_dir: Path,
    migrations: list[Migration] | None = None,
) -> MigrationReport:
    migrations = discover() if migrations is None else migrations
    existed = db_path.exists() and db_path.stat().st_size > 0
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = _connect(db_path)
    backup: Path | None = None
    try:
        applied = _applied(conn)
        known = {m.version: m for m in migrations}
        for version, checksum in applied.items():
            mig = known.get(version)
            if mig is None:
                raise JarvisError.of(
                    ErrorCode.CONFLICT,
                    f"Database is at schema version {max(applied)}, newer than this JARVIS build.",
                    hint="Run a newer JARVIS version or restore a backup.",
                )
            if mig.checksum != checksum:
                raise JarvisError.of(
                    ErrorCode.CONFLICT,
                    f"Migration {version:04d}_{mig.name} was modified after it was applied.",
                    hint="Migrations are append-only; add a new migration instead.",
                )
        previous = max(applied, default=0)
        pending = [m for m in migrations if m.version not in applied]
        report = MigrationReport(previous_version=previous, current_version=previous)
        if not pending:
            return report
        if existed and applied:
            backup = _backup(conn, backups_dir, previous)
            report.backup = backup
        for mig in pending:
            # Values are an int, a regex-validated name, a hex digest and a timestamp.
            stmt = (
                "INSERT INTO schema_migrations(version, name, checksum, applied_at) "  # noqa: S608
                f"VALUES ({mig.version}, '{mig.name}', '{mig.checksum}', '{to_iso(utc_now())}');"
            )
            try:
                conn.executescript(f"BEGIN;\n{mig.sql}\n;{stmt}\nCOMMIT;")
            except sqlite3.Error as exc:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise JarvisError.of(
                    ErrorCode.INTERNAL,
                    f"Migration {mig.version:04d}_{mig.name} failed: {exc}",
                    hint="The previous database state has been restored.",
                ) from exc
            report.applied.append(mig.version)
            report.current_version = mig.version
            log.info("applied migration %04d_%s", mig.version, mig.name)
        conn.execute("PRAGMA journal_mode=WAL")
        return report
    except JarvisError:
        conn.close()
        if report_needs_restore(backup, existed):
            if backup is not None:
                _restore(db_path, backup)
            else:
                _remove_db_files(db_path)
        raise
    finally:
        with contextlib.suppress(sqlite3.Error):
            conn.close()


def report_needs_restore(backup: Path | None, existed: bool) -> bool:
    """Restore if we took a backup, or remove a database this run created from scratch."""
    return backup is not None or not existed


def current_version(db_path: Path) -> int:
    if not db_path.exists():
        return 0
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if row is None:
            return 0
        return conn.execute("SELECT COALESCE(MAX(version),0) FROM schema_migrations").fetchone()[0]
    finally:
        conn.close()
