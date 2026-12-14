"""The transfer lists that follow the ``state/`` relocation of the three PINNED identity files:
``state.db``, ``.env`` and ``auth.json``.

Each fails SILENTLY and in opposite directions — an inclusion list stops covering the file, an
exclusion list starts shipping it — so the expectations are derived from ``hermes_home_layout``.
"""

from __future__ import annotations

import importlib
from contextlib import contextmanager
from pathlib import Path

import pytest

import hermes_home_layout as layout

STATE = "state"

# The three files the relocation takes and the category it takes them to. ``_PENDING`` is the
# only place the pending move is written down; the lists are re-derived from it.
_PENDING = (("state.db", f"{STATE}/state.db"), (".env", f"{STATE}/.env"),
            ("auth.json", f"{STATE}/auth.json"))

# ``state.db`` at both stages, read off that table.
_DB, _DB_DEST = _PENDING[0]


@contextmanager
def _contract_as_relocated():
    """Re-import the transfer lists against a contract where the three names have moved.

    ``classify`` reads the module-level LOOKUP tables at call time, so rebinding them suffices
    and the layout module is never reloaded; the list modules are re-imported again on the way out.
    """
    root_entries = layout._ROOT_ENTRIES[layout.PROFILE]
    identity = layout._IDENTITY_FILES[layout.PROFILE]
    backup = importlib.import_module("hermes_cli.backup")
    profiles = importlib.import_module("hermes_cli.profiles")
    pinned = {name for name, _ in _PENDING}
    try:
        layout._ROOT_ENTRIES[layout.PROFILE] = {**root_entries, **dict(_PENDING)}
        layout._IDENTITY_FILES[layout.PROFILE] = tuple(n for n in identity if n not in pinned)
        yield importlib.reload(backup), importlib.reload(profiles)
    finally:
        layout._ROOT_ENTRIES[layout.PROFILE] = root_entries
        layout._IDENTITY_FILES[layout.PROFILE] = identity
        importlib.reload(backup)
        importlib.reload(profiles)


def _assert_follows(backup_mod, profiles_mod):
    """The three lists, checked against a contract that has moved the three names."""
    quick = backup_mod._QUICK_STATE_FILES
    exclude = profiles_mod.DEFAULT_EXPORT_EXCLUDE_ROOT
    for name, dest in _PENDING:
        assert dest in quick, (
            f"{name!r} relocated to {dest!r} and the quick snapshot does not cover it: the "
            f"session store would stop being snapshotted with nothing to say so"
        )
        assert dest in exclude, (
            f"{name!r} relocated to {dest!r} and the export exclude list does not name it: "
            f"the archive would start carrying the file it exists to keep out"
        )


def test_the_lists_follow_the_contract_when_the_three_names_are_relocated():
    """The hazard, both directions, on the contract the later step will declare."""
    with _contract_as_relocated() as (backup_mod, profiles_mod):
        _assert_follows(backup_mod, profiles_mod)


def test_the_list_carries_both_stages_of_a_relocation():
    """A home can be at either stage, so a list carrying only the new spelling would silently stop covering the old one."""
    with _contract_as_relocated() as (backup_mod, profiles_mod):
        quick, exclude = backup_mod._QUICK_STATE_FILES, profiles_mod.DEFAULT_EXPORT_EXCLUDE_ROOT
        for name, _dest in _PENDING:
            assert name in quick, f"{name!r} dropped from the snapshot list; the root copy is live until the pass runs"
            assert name in exclude, f"{name!r} dropped from the exclude list; the root copy is still shipped otherwise"


def test_the_sidecars_follow_the_database_they_belong_to():
    """The sidecars are ADJACENT, so the exclude list derives them from the base's spellings."""
    with _contract_as_relocated() as (_backup_mod, profiles_mod):
        exclude = profiles_mod.DEFAULT_EXPORT_EXCLUDE_ROOT
        base = dict(_PENDING)["state.db"]
        for suffix in ("-shm", "-wal", "-journal"):
            assert f"{base}{suffix}" in exclude, f"{base}{suffix} not excluded next to its database"


def test_a_relocated_secret_name_still_gets_its_0600_restore():
    """``_SECRET_FILE_NAMES`` is matched on ``target.name`` at restore, so a relocation must not change it."""
    from hermes_cli.backup import _SECRET_FILE_NAMES

    with _contract_as_relocated() as (backup_mod, _profiles_mod):
        secrets = backup_mod._SECRET_FILE_NAMES
    assert secrets == _SECRET_FILE_NAMES, "the set is keyed by basename, so a relocation must not change it"
    for _name, dest in _PENDING:
        assert Path(dest).name in secrets, f"the relocated {dest!r} would come back world-readable"


def test_no_secret_name_carries_a_path_spelling():
    """A basename-keyed set with a separator in a name is unreachable at every call site."""
    from hermes_cli.backup import _SECRET_FILE_NAMES

    assert not [n for n in _SECRET_FILE_NAMES if "/" in n or "\\" in n]


def test_the_lists_are_unchanged_for_a_home_that_has_not_moved():
    """Every list names both the root spelling and the ``state/`` spelling a migrated home carries."""
    from hermes_cli.backup import _QUICK_STATE_FILES
    from hermes_cli.profiles import DEFAULT_EXPORT_EXCLUDE_ROOT, _CLONE_ALL_HISTORY_EXCLUDE_ROOT

    pinned = frozenset(name for name, _ in _PENDING)
    expected_both = frozenset(n for pair in _PENDING for n in pair)
    expected_db_both = frozenset(
        base
        for root in (_DB, _DB_DEST)
        for base in (root, f"{root}-shm", f"{root}-wal", f"{root}-journal")
    )
    expected_exclude_pinned = expected_both | (expected_db_both - {_DB, _DB_DEST})

    def _is_pinned_spelling(rel: str) -> bool:
        if rel.endswith("-journal"):
            base = rel[: -len("-journal")]
        else:
            base = rel[:-4] if rel.endswith(("-shm", "-wal")) else rel
        return Path(base).name in pinned

    for name, dest in _PENDING:
        assert name in _QUICK_STATE_FILES, f"{name!r} dropped from the snapshot list; the root copy is live until the pass runs"
        assert dest in _QUICK_STATE_FILES, f"{dest!r} missing from the snapshot list; a migrated home would stop being snapshotted"
        assert name in DEFAULT_EXPORT_EXCLUDE_ROOT, f"{name!r} dropped from the exclude list; the root copy is still shipped otherwise"
        assert dest in DEFAULT_EXPORT_EXCLUDE_ROOT, f"{dest!r} missing from the exclude list; a migrated home would start exporting it"
    assert {r for r in _QUICK_STATE_FILES if _is_pinned_spelling(r)} == expected_both
    assert {r for r in DEFAULT_EXPORT_EXCLUDE_ROOT if _is_pinned_spelling(r)} == expected_exclude_pinned
    assert {r for r in _CLONE_ALL_HISTORY_EXCLUDE_ROOT if _is_pinned_spelling(r)} == expected_db_both
    # A clone-all source hands the clone its config and secrets so it can RUN: only the session store is excluded.
    for name in (".env", "auth.json"):
        assert name not in _CLONE_ALL_HISTORY_EXCLUDE_ROOT, (
            f"a clone-all copy has to run; {name!r} belongs to the EXPORT filter"
        )


@pytest.mark.parametrize("module_name", ["hermes_cli.backup", "hermes_cli.profiles"])
def test_the_modules_import_without_a_relocation_row(module_name):
    """``contract_relpaths``, not ``get_hermes_home_path``: these lists are built at import and the plain resolver raises."""
    assert importlib.import_module(module_name) is not None


def test_a_relocated_name_on_the_data_side_is_still_excluded_at_both_spellings():
    """An exclusion list fails by INCLUDING, so a DATA-side name needs both its stages here,
    derived through ``contract_relpaths(..., side=DATA)`` rather than assumed.
    """
    from hermes_cli.home_data_layout import contract_relpaths
    from hermes_cli.profiles import DEFAULT_EXPORT_EXCLUDE_ROOT

    resolved = layout.classify(layout.DATA, "source-checks")
    assert resolved is not None, "the memo must be declared on the side that owns it"
    destination = resolved[1]
    stages = contract_relpaths("source-checks", side=layout.DATA)
    assert len(stages) == 2 and destination in stages, (
        f"the name must have two stages with the contract's destination among them; got {stages!r}"
    )
    for spelling in stages:
        assert spelling in DEFAULT_EXPORT_EXCLUDE_ROOT, spelling
    assert layout.classify(layout.PROFILE, "source-checks") is None, (
        "the profile side must not still claim a name the data side now owns"
    )

# ``copytree`` hands the ignore callback BARE entry names at whatever level it walks while the
# set is matched on the home-relative path, so the names asked about and the members expected
# back differ by a separator; a relative path passed where a name belongs comes back excluded.
_DB_NAMES = (_DB, f"{_DB}-shm", f"{_DB}-wal", f"{_DB}-journal")
_ROOT_MEMBERS = frozenset(_DB_NAMES)
_DEST_MEMBERS = frozenset(f"{STATE}/{name}" for name in _DB_NAMES)
_CONTROL = f"{STATE}/gateway.pid"
_CONTROL_NAME = Path(_CONTROL).name
_LOOKALIKE = f"skills/greet/{_DB_DEST}"


def _seed_clone_source(home: Path) -> None:
    """Create on disk every entry the ignore callback is asked about."""
    for rel in (*_ROOT_MEMBERS, *_DEST_MEMBERS, _CONTROL, _LOOKALIKE, "SOUL.md",
                "skills/greet/SKILL.md", "sessions"):
        path = home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")


def test_a_clone_never_inherits_the_source_session_store(tmp_path):
    """The exclude list is REACHABLE at ``state/``, so a clone cannot inherit the source's session store."""
    source = tmp_path / "source"
    _seed_clone_source(source)

    with _contract_as_relocated() as (_backup_mod, profiles_mod):
        exclude = profiles_mod._CLONE_ALL_HISTORY_EXCLUDE_ROOT
        ignore = profiles_mod._clone_all_copytree_ignore(source)
        at_root = ignore(str(source), [*_DB_NAMES, "SOUL.md"])
        in_state = ignore(str(source / STATE), [*_DB_NAMES, _CONTROL_NAME])

    # ``gateway.pid`` sits in the same directory and is NOT excluded: the filter is four names, not ``state/``.
    assert _ROOT_MEMBERS <= exclude, "the root copy is live until the relocation pass runs"
    assert _DEST_MEMBERS <= exclude, f"the relocated store is not excluded: {sorted(exclude)}"
    assert set(at_root) == set(_DB_NAMES)
    assert set(in_state) == set(_DB_NAMES), (
        f"the relocated session store is copied into the clone: {sorted(in_state)}"
    )


def test_the_clone_ignore_matches_a_home_relative_path_not_a_bare_name(tmp_path):
    """The set is matched on the home-relative path, not every level, so a skill's own ``state/state.db`` stays user data."""
    source = tmp_path / "source"
    _seed_clone_source(source)

    with _contract_as_relocated() as (_backup_mod, profiles_mod):
        ignore = profiles_mod._clone_all_copytree_ignore(source)
        nested_store = ignore(str(source / "skills" / "greet" / STATE), [_DB])
        nested_skill = ignore(str(source / "skills" / "greet"), ["SKILL.md"])
        at_root = ignore(str(source), ["sessions", "SOUL.md"])

    assert not nested_store, f"a skill's own state dir is user data, not source history: {nested_store}"
    assert not nested_skill
    assert set(at_root) == {"sessions"}
