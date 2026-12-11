"""WAL-safe SQLite snapshots. Direct execution needs only the standard library.

Desktop invokes this file before stopping its backend, even when application
imports cannot load. Full and quick backups use the same SQLite copy operation.
"""
import json
import logging
import os
import sqlite3
import sys
import tempfile
import time
from contextlib import suppress
from datetime import datetime, timezone, UTC
from pathlib import Path
from typing import Optional
from hermes_constants import get_hermes_category_path

logger = logging.getLogger(__name__)


# Deliberate duplication of hermes_state._STATE_DB_CANDIDATES: this file runs
# under `python -I -S` from the desktop updater, so the resolver itself is not
# importable here (stdlib only). Removing the duplication belongs to a future
# where this file can import the resolver.
# Drift gate: tests/hermes_state/test_state_db_ladder.py pins this tuple to the
# contract row hermes_state derives its own ladder from.
_STATE_DB_CANDIDATES = ("state/state.db", "state.db")


def _resolve_state_db(home: Path) -> Path:
    """First existing candidate in list order, else the DESTINATION (a fresh home is born there)."""
    for rel in _STATE_DB_CANDIDATES:
        candidate = home / rel
        if candidate.exists():
            return candidate
    return home / _STATE_DB_CANDIDATES[0]


class _SQLiteBackupTimeout(RuntimeError):
    """Raised when a SQLite snapshot remains busy past its deadline."""


def _close_quietly(conn: Optional[sqlite3.Connection]) -> None:
    if conn is not None:
        with suppress(Exception):
            conn.close()


def _safe_copy_db(src: Path, dst: Path, *, timeout_seconds: float = 10.0) -> bool:
    """Copy a SQLite database with the backup() API (WAL-safe consistent snapshot).

    Fails closed when no consistent snapshot can be made: copying only the main file loses WAL data.
    """
    conn = backup_conn = None
    try:
        # sqlite3.connect() creates a missing destination with the process
        # umask, which is commonly 0022 (0644).  Snapshot databases contain
        # session and tool state, so create the inode owner-only before SQLite
        # writes its first byte.  O_NOFOLLOW also refuses a planted symlink on
        # platforms that support it.  Tighten an existing internal staging
        # file as well (NamedTemporaryFile callers already create it 0600).
        if os.name != "nt":
            open_flags = os.O_WRONLY | os.O_CREAT
            if hasattr(os, "O_NOFOLLOW"):
                open_flags |= os.O_NOFOLLOW
            secure_fd = os.open(dst, open_flags, 0o600)
            try:
                os.fchmod(secure_fd, 0o600)
            finally:
                os.close(secure_fd)
        # timeout=0.0 disables sqlite3's implicit busy wait so the progress callback owns the
        # full locked-source deadline instead of adding the default timeout before each callback.
        conn = sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True, timeout=0.0)
        backup_conn = sqlite3.connect(str(dst))
        busy_deadline = time.monotonic() + max(0.0, timeout_seconds)

        def _check_backup_progress(status: int, _remaining: int, _total: int) -> None:
            nonlocal busy_deadline
            now = time.monotonic()
            if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                if now >= busy_deadline:
                    raise _SQLiteBackupTimeout(f"database remained locked for {timeout_seconds:g} seconds")
            else:
                busy_deadline = now + max(0.0, timeout_seconds)

        conn.backup(backup_conn, pages=256, progress=_check_backup_progress, sleep=0.1)
        return True
    except Exception as exc:
        logger.warning("SQLite safe copy failed for %s: %s", src, exc)
        # Windows won't remove the partial destination while SQLite still has it open.
        _close_quietly(backup_conn)
        backup_conn = None
        with suppress(OSError):
            dst.unlink(missing_ok=True)
        return False
    finally:
        _close_quietly(backup_conn)
        _close_quietly(conn)


def _emergency_snapshot_dir(home: Path, name: str) -> Path:
    """Where the pre-update emergency snapshot named *name* goes, per the layout contract.

    The contract declares ``state.db.<kind>.bak`` a ``backups``-category derived name, and this
    module has to honour it from both sides: writing at the home root would put the file back
    where the migration just moved it from, on every desktop update, forever.

    It asks ``hermes_home_layout`` directly rather than ``hermes_constants`` because the
    desktop runs this file with ``-I -S`` precisely so a half-installed environment cannot
    stop the snapshot — the table is stdlib-only data with no import-time I/O, and the repo
    root goes on the path from ``__file__`` the way ``scripts/check_home_layout.py`` does. If
    that import is not available at all (the module copied out of a checkout), the snapshot
    still happens: an emergency receipt is a precaution, and failing to take it because a
    lookup table was unreachable is the worse of the two outcomes.
    """
    try:
        root = str(Path(__file__).resolve().parent.parent)
        if root not in sys.path:
            sys.path.insert(0, root)
        import hermes_home_layout as layout

        derived = layout.classify_derived(layout.PROFILE, name)
        if derived is not None and derived[0] == "backups":
            return home / derived[0]
    except Exception:  # a precaution must not depend on a table being importable
        logger.warning("Could not read the home layout contract; snapshotting into backups/")
    return get_hermes_category_path("backups", home=home)


def preflight_state_db(home: Path) -> dict:
    """Publish an emergency snapshot; do not prune recovery files on failure."""
    source = _resolve_state_db(home)
    if not source.exists():
        return {"path": None, "message": "state.db not found (fresh install?)"}
    prefix = "state.db.pre-update-emergency-"
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%S-%fZ")
    name = f"{prefix}{stamp}-{os.getpid()}.bak"
    directory = _emergency_snapshot_dir(home, name)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"path": None, "message": f"could not create {directory}: {exc}"}
    destination = directory / name
    # Staged beside the destination, not beside the database: ``os.replace`` is only atomic
    # within a directory, and a partial copy that survives a crash next to a live store is
    # exactly the kind of file a later reader mistakes for a snapshot.
    fd, staged_name = tempfile.mkstemp(prefix=prefix, suffix=".partial", dir=directory)
    os.close(fd)
    staged = Path(staged_name)
    try:
        if not _safe_copy_db(source, staged):
            raise RuntimeError("SQLite safe copy failed; previous emergency snapshots were retained")
        connection = sqlite3.connect(str(staged))
        try:
            result = connection.execute("PRAGMA quick_check").fetchall()
            if result != [("ok",)]:
                raise RuntimeError(f"SQLite snapshot integrity check failed: {result}")
        finally:
            connection.close()
        size = staged.stat().st_size
        os.replace(staged, destination)
    finally:
        staged.unlink(missing_ok=True)
    for old in sorted(directory.glob(f"{prefix}*.bak"), reverse=True)[2:]:
        try:
            old.unlink()
        except OSError as exc:
            logger.warning("Could not prune emergency snapshot %s: %s", old, exc)
    return {"path": str(destination), "bytes": size}


if __name__ == "__main__":
    print(json.dumps(preflight_state_db(Path(sys.argv[1]))))
