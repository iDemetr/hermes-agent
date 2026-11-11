"""The ``state.db`` ladder is one shared walk, and its ``-I -S`` copy cannot drift from it.

Two readers resolve the session store's spelling: ``hermes_state`` (through
``hermes_constants.first_existing_home_entry``, with the candidate spells read off the
home-layout contract) and ``hermes_cli.backup_sqlite``, which runs under ``python -I -S``
before the application can load and therefore keeps its own tuple. The parity tests below
are the drift gate between them.

The three home shapes the ladder has to answer, and why the fallback is the ROOT spelling:

* migrated — ``state/state.db`` exists, so it wins even if a root copy survived beside it;
* not migrated — only the root copy exists, which the fallback rung keeps serving;
* fresh — neither exists, so resolution is the DESTINATION (``state/state.db``). That is the
  spelling the contract gives the store and the one every by-name reader already resolves, so a
  fresh home is born at the destination instead of being born legacy and moved later (TD-12 row
  c). ``fallback`` is still required rather than defaulting in the helper, because the fallback
  belongs to the name's own policy. End-to-end coverage of the same rule:
  ``tests/hermes_state/test_state_db_location_ladder.py``.

The predicate is plain existence on purpose: a zero-byte ``state.db`` is a damage signature
the store opens and quarantines, not an empty stub to skip past (unlike ``.env``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

import hermes_home_layout as home_layout
from hermes_constants import first_existing_home_entry
from hermes_state import default_db_path_for


def _spell(home: Path, rel: str) -> Path:
    """Create *rel* (an empty file is enough; the ladder asks ``exists``) and return it."""
    path = home / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def _candidates(home: Path) -> tuple[Path, Path]:
    return home / "state" / "state.db", home / "state.db"


def test_the_destination_wins_when_both_spellings_exist(tmp_path):
    """Read-first-new: a root copy a migration left behind must not shadow the moved store."""
    destination, legacy = _candidates(tmp_path)
    destination.parent.mkdir()
    destination.write_bytes(b"")
    legacy.write_bytes(b"")

    assert first_existing_home_entry(_candidates(tmp_path), fallback=legacy) == destination


def test_the_legacy_spelling_is_served_while_the_destination_is_absent(tmp_path):
    """An unmigrated home keeps the store it has rather than resolving to a path nobody wrote."""
    legacy = _spell(tmp_path, "state.db")

    assert first_existing_home_entry(_candidates(tmp_path), fallback=legacy) == legacy


def test_nothing_present_resolves_the_required_fallback(tmp_path):
    """Two callers, two fresh-home answers: the destination or the root copy, whichever the
    caller passes — the helper has no implicit default that could choose one by accident."""
    destination, legacy = _candidates(tmp_path)

    assert first_existing_home_entry(_candidates(tmp_path), fallback=destination) == destination
    assert first_existing_home_entry(_candidates(tmp_path), fallback=legacy) == legacy


def test_the_predicate_decides_not_existence(tmp_path):
    """``accept`` is the caller's name semantics; it can refuse the destination and hand back a
    spelling plain ``exists`` would have skipped (the ``.env`` empty-stub rule is this shape)."""
    destination, legacy = _candidates(tmp_path)
    destination.parent.mkdir()
    destination.write_bytes(b"")
    legacy.write_bytes(b"")

    assert first_existing_home_entry(_candidates(tmp_path), fallback=legacy) == destination
    assert first_existing_home_entry(
        _candidates(tmp_path), accept=lambda path: path == legacy, fallback=destination
    ) == legacy
    assert first_existing_home_entry(
        _candidates(tmp_path), accept=lambda _path: False, fallback=legacy
    ) == legacy


@pytest.mark.parametrize(
    ("spelling", "expected"),
    [
        ("state/state.db", "state/state.db"),
        ("state.db", "state.db"),
        (None, "state/state.db"),
    ],
)
def test_default_db_path_for_reads_the_same_ladder(tmp_path, spelling, expected):
    """The named-profile resolver is the ladder, not a second copy of it: migrated, unmigrated
    and fresh homes each keep the spelling they had while ``state.db`` relocates."""
    home = tmp_path / "profiles" / "work"
    home.mkdir(parents=True)
    if spelling is not None:
        _spell(home, spelling)

    assert default_db_path_for(home) == home / expected


def test_backup_sqlite_keeps_the_contract_ladder():
    """The desktop updater's ``-I -S`` copy must name the same rows ``hermes_state`` derives
    from ``hermes_home_layout.PROFILE_ROOT_ENTRIES``. A contract relocation or a hand-edit of
    either tuple turns this red instead of splitting the two readers silently."""
    import hermes_state
    from hermes_cli import backup_sqlite

    contract = (home_layout.classify(home_layout.PROFILE, "state.db")[1], "state.db")
    assert hermes_state._STATE_DB_CANDIDATES == ("state/state.db", "state.db")
    assert backup_sqlite._STATE_DB_CANDIDATES == contract


@pytest.mark.parametrize("spelling", ["state/state.db", "state.db", None])
def test_backup_sqlite_resolves_the_same_spelling(tmp_path, spelling):
    """Tuple parity is not enough if the walks differ: both resolvers answer the same path for
    each of the three home shapes."""
    from hermes_cli import backup_sqlite

    home = tmp_path / "profiles" / "work"
    home.mkdir(parents=True)
    if spelling is not None:
        _spell(home, spelling)

    assert backup_sqlite._resolve_state_db(home) == default_db_path_for(home)
