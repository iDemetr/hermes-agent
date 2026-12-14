"""Which spelling of ``state.db`` each reader resolves, and parity with its ``-I -S`` twin.

``hermes_cli.backup_sqlite`` runs under ``python -I -S`` and keeps its own tuple; the parity tests are the drift gate.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import hermes_home_layout as home_layout
from hermes_constants import first_existing_home_entry
from hermes_state import default_db_path_for


def _spell(home: Path, rel: str) -> Path:
    path = home / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def _candidates(home: Path) -> tuple[Path, Path]:
    return home / "state" / "state.db", home / "state.db"


def test_the_destination_wins_when_both_spellings_exist(tmp_path):
    destination, legacy = _candidates(tmp_path)
    destination.parent.mkdir()
    destination.write_bytes(b"")
    legacy.write_bytes(b"")

    assert first_existing_home_entry(_candidates(tmp_path), fallback=legacy) == destination


def test_the_legacy_spelling_is_served_while_the_destination_is_absent(tmp_path):
    legacy = _spell(tmp_path, "state.db")

    assert first_existing_home_entry(_candidates(tmp_path), fallback=legacy) == legacy


def test_nothing_present_resolves_the_required_fallback(tmp_path):
    destination, legacy = _candidates(tmp_path)

    assert first_existing_home_entry(_candidates(tmp_path), fallback=destination) == destination
    assert first_existing_home_entry(_candidates(tmp_path), fallback=legacy) == legacy


def test_the_predicate_decides_not_existence(tmp_path):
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
    home = tmp_path / "profiles" / "work"
    home.mkdir(parents=True)
    if spelling is not None:
        _spell(home, spelling)

    assert default_db_path_for(home) == home / expected


def test_backup_sqlite_keeps_the_contract_ladder():
    import hermes_state
    from hermes_cli import backup_sqlite

    contract = (home_layout.classify(home_layout.PROFILE, "state.db")[1], "state.db")
    assert hermes_state._STATE_DB_CANDIDATES == ("state/state.db", "state.db")
    assert backup_sqlite._STATE_DB_CANDIDATES == contract


@pytest.mark.parametrize("spelling", ["state/state.db", "state.db", None])
def test_backup_sqlite_resolves_the_same_spelling(tmp_path, spelling):
    from hermes_cli import backup_sqlite

    home = tmp_path / "profiles" / "work"
    home.mkdir(parents=True)
    if spelling is not None:
        _spell(home, spelling)

    assert backup_sqlite._resolve_state_db(home) == default_db_path_for(home)
