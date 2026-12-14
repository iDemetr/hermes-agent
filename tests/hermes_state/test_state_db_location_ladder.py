"""``state.db`` resolves new-first: ``state/state.db`` when present, else the root spelling.

A fresh home is born at the destination, ``state/state.db``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import hermes_state
from hermes_state import SessionDB, _default_db_path, default_db_path_for


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "hermes-home"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    # The hermetic conftest re-pins ``DEFAULT_DB_PATH``, which outranks the ladder.
    monkeypatch.setattr(hermes_state, "DEFAULT_DB_PATH", hermes_state._IMPORT_DEFAULT_DB_PATH)
    return root


def _seed(path: Path, marker: str) -> Path:
    """SQLite image whose ``ladder_marker`` row names the spelling that was opened."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE ladder_marker (marker TEXT)")
        conn.execute("INSERT INTO ladder_marker VALUES (?)", (marker,))
        conn.commit()
    finally:
        conn.close()
    return path


def _marker(path: Path) -> str | None:
    if not path.exists():
        return None
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT marker FROM ladder_marker").fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def test_a_home_that_has_not_migrated_keeps_serving_the_root_database(home):
    """The upgrade case: an unmigrated home must not open an empty destination beside its store."""
    _seed(home / "state.db", "root")

    assert _default_db_path() == home / "state.db"
    assert not (home / "state").exists(), "resolution must not create the destination directory"


def test_a_relocated_database_is_resolved_when_it_exists(home):
    """A home a migration pass has already moved is served from ``state/``."""
    _seed(home / "state" / "state.db", "new")

    assert _default_db_path() == home / "state" / "state.db"


def test_the_new_spelling_wins_when_both_copies_exist(home):
    """Read-first-new, proven by the write: the session lands in the ``state/`` image."""
    _seed(home / "state.db", "root")
    _seed(home / "state" / "state.db", "new")

    assert _default_db_path() == home / "state" / "state.db"

    with SessionDB() as db:
        db.create_session("s_ladder", source="cli")

    assert _marker(home / "state" / "state.db") == "new"
    assert _marker(home / "state.db") == "root", "the root image must not have been written to"


def test_a_fresh_home_writes_the_contract_destination(home):
    """A fresh home is born at the contract destination, ``state/state.db``."""
    assert not (home / "state").exists()

    assert _default_db_path() == home / "state" / "state.db"

    with SessionDB() as db:
        db.create_session("s_fresh", source="cli")

    assert (home / "state" / "state.db").exists()
    assert not (home / "state.db").exists()


def test_a_repointed_default_constant_and_an_explicit_path_both_win_over_the_ladder(home, monkeypatch):
    """Neither a re-pointed ``DEFAULT_DB_PATH`` nor an explicit ``db_path`` loses to the ladder."""
    _seed(home / "state" / "state.db", "new")

    repointed = home / "elsewhere" / "pinned.db"
    monkeypatch.setattr(hermes_state, "DEFAULT_DB_PATH", repointed)
    assert _default_db_path() == repointed

    explicit = home / "explicit.db"
    _seed(explicit, "explicit")
    with SessionDB(db_path=explicit) as db:
        db.create_session("s_explicit", source="cli")
        assert db.db_path == explicit

    assert _marker(explicit) == "explicit"
    assert _marker(home / "state" / "state.db") == "new", "an explicit path must not reach the ladder"


def test_the_registry_shares_the_one_resolver(home):
    """``acquire()`` with no argument resolves through the same resolver, not a second spelling."""
    from hermes_state_registry import acquire

    _seed(home / "state" / "state.db", "new")

    db = acquire()
    try:
        assert db.db_path == Path(_default_db_path()).resolve()
    finally:
        db.close()


def test_a_named_home_that_has_not_migrated_keeps_the_root_spelling(tmp_path):
    """The explicit-home twin of the ambient fallback: an unmigrated profile keeps the root copy."""
    named = tmp_path / "profiles" / "work"
    named.mkdir(parents=True)
    _seed(named / "state.db", "root")

    assert default_db_path_for(named) == named / "state.db"
    assert not (named / "state").exists(), "resolution must not create the destination directory"


def test_a_named_home_with_a_relocated_database_resolves_there(tmp_path):
    """A named profile a migration pass has already moved is served from ``state/``."""
    named = tmp_path / "profiles" / "work"
    (named / "state").mkdir(parents=True)
    _seed(named / "state" / "state.db", "new")

    assert default_db_path_for(named) == named / "state" / "state.db"


def test_the_new_spelling_wins_for_a_named_home_when_both_copies_exist(tmp_path):
    """Read-first-new holds for an explicit home too, including a ``str`` home."""
    named = tmp_path / "profiles" / "work"
    (named / "state").mkdir(parents=True)
    _seed(named / "state.db", "root")
    _seed(named / "state" / "state.db", "new")

    assert default_db_path_for(str(named)) == named / "state" / "state.db"


def test_a_fresh_named_home_defaults_to_the_contract_destination(tmp_path):
    """A fresh named profile resolves the contract destination, ``state/state.db``."""
    named = tmp_path / "profiles" / "work"
    named.mkdir(parents=True)

    assert default_db_path_for(named) == named / "state" / "state.db"

    with SessionDB(db_path=default_db_path_for(named)) as db:
        db.create_session("s_fresh_named", source="cli")

    assert (named / "state" / "state.db").exists()
    assert not (named / "state.db").exists()
