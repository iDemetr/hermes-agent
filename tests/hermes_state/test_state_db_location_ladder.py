"""The session database resolves new-first: ``state/state.db`` when it is there, the root spelling
when it is not.

``state.db`` relocates to ``state/`` per its ``PROFILE_ROOT_ENTRIES`` row; readers use the new->legacy ladder, root served until migration moves it. The
canonical resolver carries a transitional ladder instead, and these tests pin the three states a
home can be in while that is true:

* migrated (the ``state/`` copy exists) — read and written there;
* not migrated (only the root copy) — unchanged behaviour, which is the whole point of a fallback;
* fresh (neither copy) — the DESTINATION spelling, ``state/state.db``: the contract places the
  store there and a fresh home is born at the destination, so nothing has to migrate it. The old
  root fallback existed because identity detection was said to read the root copy; ``state.db``
  is not an identity marker any more (``hermes_constants._PROFILE_IDENTITY_MARKERS``), and the
  one reader that still spells the root copy (``container_boot._IDENTITY_MARKERS``) asks about
  pre-refactor volumes, which have that copy from the old code.

The fresh-home case is the one that cannot be exercised by a passing run of an upgraded install,
so it is asserted directly: it is the assertion that fails first if the ladder is ever written
new-first-last.

The sidecars need no assertion of their own and are deliberately not given one. ``-wal``/``-shm`` are
derived from the RESOLVED database path (``db_path.with_name(db_path.name + "-wal")``), so they land
beside whichever spelling the ladder picked; a test that hardcoded a spelling here would freeze the
root one and fight the ladder rather than guard it.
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
    # The hermetic conftest re-pins ``DEFAULT_DB_PATH`` to ITS isolation home (test isolation for
    # every other argless SessionDB in the suite), and the re-pointed constant is the arm of
    # ``_default_db_path`` that outranks the ladder. Handing it back to the import value is what
    # lets these tests exercise the ladder branch rather than the conftest's constant.
    monkeypatch.setattr(hermes_state, "DEFAULT_DB_PATH", hermes_state._IMPORT_DEFAULT_DB_PATH)
    return root


def _seed(path: Path, marker: str) -> Path:
    """A real SQLite image carrying a ``ladder_marker`` table, so which spelling a reader
    actually opened is answerable from the file rather than from the resolved string."""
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
    """The upgrade case. Falling back to the root spelling is what stops this ladder from opening
    an empty ``state/state.db`` beside a populated root store and presenting a user with every
    session they ever had gone missing."""
    _seed(home / "state.db", "root")

    assert _default_db_path() == home / "state.db"
    assert not (home / "state").exists(), "resolution must not create the destination directory"


def test_a_relocated_database_is_resolved_when_it_exists(home):
    """A home a migration pass has already moved is served from ``state/`` — and the canonical
    resolver is the answer, not a second copy of the line."""
    _seed(home / "state" / "state.db", "new")

    assert _default_db_path() == home / "state" / "state.db"


def test_the_new_spelling_wins_when_both_copies_exist(home):
    """Read-first-new, proven by the write rather than by the string: a store left at the root
    alongside the relocated one must not shadow the one the rest of the tree moved with it, and the
    session written through the default constructor has to land in the ``state/`` image."""
    _seed(home / "state.db", "root")
    _seed(home / "state" / "state.db", "new")

    assert _default_db_path() == home / "state" / "state.db"

    with SessionDB() as db:
        db.create_session("s_ladder", source="cli")

    assert _marker(home / "state" / "state.db") == "new"
    assert _marker(home / "state.db") == "root", "the root image must not have been written to"


def test_a_fresh_home_writes_the_contract_destination(home):
    """Neither copy exists, so resolution lands on ``state/state.db``: the contract's row for the
    store and the path every by-name reader resolves. A fresh home is born at the destination
    rather than legacy at the root and moved later (TD-12 row c)."""
    assert not (home / "state").exists()

    assert _default_db_path() == home / "state" / "state.db"

    with SessionDB() as db:
        db.create_session("s_fresh", source="cli")

    assert (home / "state" / "state.db").exists()
    assert not (home / "state.db").exists()


def test_a_repointed_default_constant_and_an_explicit_path_both_win_over_the_ladder(home, monkeypatch):
    """Neither override is an env var and neither is ``state.db``-specific — ``DEFAULT_DB_PATH`` is
    the seam tests and callers re-point, and ``SessionDB(db_path=...)`` / ``acquire(db_path=...)``
    are how an operator and a profile's sibling handle name a different store. Both have to survive
    a ladder, or the fallback becomes the only spelling anything can reach."""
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
    """``acquire()`` with no argument is the multiplex gateway's writer. A second spelling here is
    the drift this ladder exists to prevent — the same contract ``hermes_cli.config.get_env_path``
    delegates to honour for the secrets file."""
    from hermes_state_registry import acquire

    _seed(home / "state" / "state.db", "new")

    db = acquire()
    try:
        assert db.db_path == Path(_default_db_path()).resolve()
    finally:
        db.close()


def test_a_named_home_that_has_not_migrated_keeps_the_root_spelling(tmp_path):
    """The explicit-home twin of the ambient fallback: a named profile resolves from its own
    home argument (never the ambient ``HERMES_HOME``), so an unmigrated profile keeps serving
    the root copy."""
    named = tmp_path / "profiles" / "work"
    named.mkdir(parents=True)
    _seed(named / "state.db", "root")

    assert default_db_path_for(named) == named / "state.db"
    assert not (named / "state").exists(), "resolution must not create the destination directory"


def test_a_named_home_with_a_relocated_database_resolves_there(tmp_path):
    """A named profile a migration pass has already moved is served from ``state/`` — the read
    a hardcoded ``home / "state.db"`` would miss, stranding the profile on a stale root copy."""
    named = tmp_path / "profiles" / "work"
    (named / "state").mkdir(parents=True)
    _seed(named / "state" / "state.db", "new")

    assert default_db_path_for(named) == named / "state" / "state.db"


def test_the_new_spelling_wins_for_a_named_home_when_both_copies_exist(tmp_path):
    """Read-first-new holds for an explicit home too (``str`` input: several call sites hand a
    string home down)."""
    named = tmp_path / "profiles" / "work"
    (named / "state").mkdir(parents=True)
    _seed(named / "state.db", "root")
    _seed(named / "state" / "state.db", "new")

    assert default_db_path_for(str(named)) == named / "state" / "state.db"


def test_a_fresh_named_home_defaults_to_the_contract_destination(tmp_path):
    """Neither copy exists, so the explicit-home ladder defaults to ``state/state.db``: a write
    through the resolver on a fresh profile lands at the contract destination (TD-12 row c)."""
    named = tmp_path / "profiles" / "work"
    named.mkdir(parents=True)

    assert default_db_path_for(named) == named / "state" / "state.db"

    with SessionDB(db_path=default_db_path_for(named)) as db:
        db.create_session("s_fresh_named", source="cli")

    assert (named / "state" / "state.db").exists()
    assert not (named / "state.db").exists()
