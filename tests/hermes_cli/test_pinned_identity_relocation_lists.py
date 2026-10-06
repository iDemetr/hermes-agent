"""The transfer lists that must survive the ``state/`` relocation of the three PINNED
identity files, and one that must not be touched when it happens.

``state.db``, ``.env`` and ``auth.json`` are identity-pinned at the home root, so
``hermes_home_layout`` resolves each of them to its own name today. They are the three
files a later step intends to relocate into ``state/``, and that step is not this one.
What is this one is the four lists those names appear in, because each of them fails
SILENTLY at the moment the move lands and in opposite directions:

* ``backup._QUICK_STATE_FILES`` is an INCLUSION list. A name that stops matching means the
  session store is no longer snapshotted, so a failed restore has nothing to restore from
  and the pre-update safety net quietly stops being one.
* ``profiles.DEFAULT_EXPORT_EXCLUDE_ROOT`` is an EXCLUSION list. The same drift fails by
  INCLUDING: the session store and both credential stores would start being packaged into
  a profile export, which is the worse direction because the archive is handed to someone.
* ``backup._SECRET_FILE_NAMES`` is neither. It is a BASENAME-keyed chmod-0600 set consulted
  at restore, and the basename of a file does not change when the file moves, so the correct
  edit here is none. The test proves that by asserting the set is basename-keyed and free of
  path spellings, which is what makes adding ``state/state.db`` to it wrong rather than
  merely redundant.

``profiles._CLONE_ALL_HISTORY_EXCLUDE_ROOT`` is the third EXCLUSION list, and the one whose
  drift is the worst of the four, because a ``--clone-all`` copy that inherits the source's
  session store is not a bloated archive: it is two profiles reading one history. Its matcher
  is the only one of these that is NOT keyed by basename, so it gets its own reachability
  tests — a spelled entry nothing can match is the failure this file exists to prevent.

The three lists are asserted by DERIVING them from a simulated relocation, not by spelling
out ``state/state.db``: the expectation is built from ``hermes_home_layout`` and the tables
are re-imported under it, so a test here fails the moment the list stops following the
contract, and keeps passing when the contract changes the destination. A literal would do
the opposite of both.
"""

from __future__ import annotations

import importlib
from contextlib import contextmanager
from pathlib import Path

import pytest

import hermes_home_layout as layout

STATE = "state"

# The three files the relocation takes, and the category it takes them to. Spelled as a
# table rather than a tuple literal at each use because the WHOLE point of these tests is
# that the lists are re-derived when this table changes — ``_pending`` is the only place
# the pending move is written down, so the production lists and this file cannot disagree
# about which names are involved.
_PENDING = (("state.db", f"{STATE}/state.db"), (".env", f"{STATE}/.env"),
            ("auth.json", f"{STATE}/auth.json"))

# ``state.db`` at both stages, read off that one table: the pinned spelling every list spells
# today, and the destination the move will write.
_DB, _DB_DEST = _PENDING[0]


@contextmanager
def _contract_as_relocated():
    """Re-import the transfer lists against a contract where the three names have moved.

    ``hermes_home_layout.classify`` reads the module-level LOOKUP tables (``_ROOT_ENTRIES`` /
    ``_IDENTITY_FILES``, built from the public ones at import) at CALL time, so rebinding those
    two entries is enough and the layout module is deliberately NOT reloaded — reloading it
    would re-execute the module and re-derive both tables from the public ones, undoing the
    patch. Only the two modules that build the lists are re-imported.

    The identity pin has to be dropped as well as a row added, because ``classify`` resolves
    identity FIRST — which is exactly why the plain resolver raises for these names today,
    and why a table row alone would be inert. Both list modules are re-imported again on the
    way out so no re-derived module state outlives the patch; a reload left in place would
    leak a contract-shaped ``_QUICK_STATE_FILES`` into every later test in the session.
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
    """A home can be at either stage: the relocation pass has not run on an upgraded
    install until it has, and it can lag by one start. A list that carried only the new
    spelling would stop covering the old one — silently, because every consumer of these
    lists skips a path that is not there."""
    with _contract_as_relocated() as (backup_mod, profiles_mod):
        quick, exclude = backup_mod._QUICK_STATE_FILES, profiles_mod.DEFAULT_EXPORT_EXCLUDE_ROOT
        for name, _dest in _PENDING:
            assert name in quick, f"{name!r} dropped from the snapshot list; the root copy is live until the pass runs"
            assert name in exclude, f"{name!r} dropped from the exclude list; the root copy is still shipped otherwise"


def test_the_sidecars_follow_the_database_they_belong_to():
    """``state.db``'s sidecars are ADJACENT, not relocatable on their own, so the exclude
    list has to derive them from the BASE's spellings. Derived from the base they cover both
    stages for free; listed by contract they would only ever be named where they cannot
    live, and a WAL that stayed behind at the root would ship beside no database."""
    with _contract_as_relocated() as (_backup_mod, profiles_mod):
        exclude = profiles_mod.DEFAULT_EXPORT_EXCLUDE_ROOT
        base = dict(_PENDING)["state.db"]
        for suffix in ("-shm", "-wal", "-journal"):
            assert f"{base}{suffix}" in exclude, f"{base}{suffix} not excluded next to its database"


def test_a_relocated_secret_name_still_gets_its_0600_restore():
    """``_SECRET_FILE_NAMES`` is consulted on ``target.name`` at restore, so a file that
    moved keeps matching on its basename. This is the assertion that makes adding a
    ``state/``-relative entry to that set a BUG: it could never match, and it would sit
    beside the real coverage looking like the coverage."""
    from hermes_cli.backup import _SECRET_FILE_NAMES

    with _contract_as_relocated() as (backup_mod, _profiles_mod):
        secrets = backup_mod._SECRET_FILE_NAMES
    assert secrets == _SECRET_FILE_NAMES, "the set is keyed by basename, so a relocation must not change it"
    for _name, dest in _PENDING:
        assert Path(dest).name in secrets, f"the relocated {dest!r} would come back world-readable"


def test_no_secret_name_carries_a_path_spelling():
    """The set is matched by basename, so a name with a separator in it is unreachable at
    every call site — dead weight that reads as relocated coverage."""
    from hermes_cli.backup import _SECRET_FILE_NAMES

    assert not [n for n in _SECRET_FILE_NAMES if "/" in n or "\\" in n]


def test_the_lists_are_unchanged_for_a_home_that_has_not_moved():
    """Both stages covered whether or not the relocation pass has run: with the three
    names relocated by the contract, every list must name exactly the root spelling it
    has always named AND the ``state/`` spelling a migrated home carries."""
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
    # A --clone-all source hands the clone its config and secrets so it can RUN, so the
    # credential stores are not this set's business — only the session store is.
    for name in (".env", "auth.json"):
        assert name not in _CLONE_ALL_HISTORY_EXCLUDE_ROOT, (
            f"a clone-all copy has to run; {name!r} belongs to the EXPORT filter"
        )


@pytest.mark.parametrize("module_name", ["hermes_cli.backup", "hermes_cli.profiles"])
def test_the_modules_import_without_a_relocation_row(module_name):
    """The reason ``contract_relpaths`` and not ``get_hermes_home_path``: these lists are
    built at import, and the plain resolver raises ``KeyError`` for a name the contract does
    not place. A name the contract does not place comes back as ITSELF, so a list built
    through it can never fail to import — which is what lets a pinned name be spelled
    correctly today and relocated later without a second edit."""
    assert importlib.import_module(module_name) is not None


def test_a_relocated_name_on_the_data_side_is_still_excluded_at_both_spellings():
    """An EXCLUSION list fails by INCLUDING, so a name declared on the DATA side needs its
    destination named here too.

    ``DEFAULT_EXPORT_EXCLUDE_ROOT`` spelled ``source-checks`` as a bare literal while the contract
    placed it at ``cache/source-checks`` — so the list named one of the two spellings of a
    relocated name, and an exclude list that skips a stage is wrong whether or not anything
    currently reaches that stage (today the export callback drops the whole top-level ``cache``
    entry via PM_RUNTIME_ROOT_DIRS, so the missing row was not the thing keeping the live
    spelling out of an archive). Derived through ``contract_relpaths(..., side=DATA)`` it now
    carries both stages, and both are derived from the contract rather than assumed.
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


# ``--clone-all``: the session store at both stages, a control entry that shares the relocated
# directory, and a same-named look-alike nested under a skill where it is user data.
#
# ``copytree`` hands the ignore callback BARE entry names at whatever level it walks, while the
# set is matched on the home-relative path — so the names asked about and the members expected
# back differ by a separator, and conflating the two is how a matcher regression would hide:
# ``_non_exportable_entries`` drops any entry it cannot ``lstat``, so a relative path passed
# where a name belongs comes back "excluded" as vanished mid-walk and the assertion passes for
# free. Hence three lists, not one.
_DB_NAMES = (_DB, f"{_DB}-shm", f"{_DB}-wal", f"{_DB}-journal")            # the names asked about, at either level
_ROOT_MEMBERS = frozenset(_DB_NAMES)                    # what the set must hold at the root
_DEST_MEMBERS = frozenset(f"{STATE}/{name}" for name in _DB_NAMES)
_CONTROL = f"{STATE}/gateway.pid"
_CONTROL_NAME = Path(_CONTROL).name
_LOOKALIKE = f"skills/greet/{_DB_DEST}"


def _seed_clone_source(home: Path) -> None:
    """Create on disk every entry the ignore callback is asked about.

    Files, not a name list, for the reason above: a name with nothing behind it comes back
    excluded as "vanished mid-walk", and then every assertion below holds for the wrong reason.
    """
    for rel in (*_ROOT_MEMBERS, *_DEST_MEMBERS, _CONTROL, _LOOKALIKE, "SOUL.md",
                "skills/greet/SKILL.md", "sessions"):
        path = home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")


def test_a_clone_never_inherits_the_source_session_store(tmp_path):
    """The one test here that proves the exclude list is REACHABLE, which is what the
    ``state/``-relative spelling needs and a root-only matcher could not give it.

    ``_EXPORT_CREDENTIAL_FILES`` and ``_SECRET_FILE_NAMES`` are basename-keyed, so a moved file
    keeps matching for free and a path entry in either would be dead weight. This set is matched
    on the home-relative path precisely because the session store is the one entry that moves
    OFF the root: with a root-only matcher the ``state/`` spelling is unreachable, the ignore
    callback returns nothing for it, and ``--clone-all`` copies the source's live session store
    into the clone — two profiles reading one history, the scoping violation profiles.py's own
    AGENTS.md forbids.
    """
    source = tmp_path / "source"
    _seed_clone_source(source)

    with _contract_as_relocated() as (_backup_mod, profiles_mod):
        exclude = profiles_mod._CLONE_ALL_HISTORY_EXCLUDE_ROOT
        ignore = profiles_mod._clone_all_copytree_ignore(source)
        at_root = ignore(str(source), [*_DB_NAMES, "SOUL.md"])
        in_state = ignore(str(source / STATE), [*_DB_NAMES, _CONTROL_NAME])

    # Both stages named, and the exclude list reachable: a spelling no matcher can act on is
    # the same failure as no spelling at all, one step later.
    assert _ROOT_MEMBERS <= exclude, "the root copy is live until the relocation pass runs"
    assert _DEST_MEMBERS <= exclude, f"the relocated store is not excluded: {sorted(exclude)}"
    assert set(at_root) == set(_DB_NAMES)
    # ``gateway.pid`` sits in the same relocated directory and is NOT excluded — the filter is
    # not a blanket ban on ``state/``, it is the session store's four names or nothing. The
    # returned names are bare either way; which member they matched is what the two asserts
    # above pin, since the callback can only report the name copytree handed it.
    assert set(in_state) == set(_DB_NAMES), (
        f"the relocated session store is copied into the clone: {sorted(in_state)}"
    )


def test_the_clone_ignore_matches_a_home_relative_path_not_a_bare_name(tmp_path):
    """The precision guard on the fix: matching the set at EVERY level — the obvious way to
    reach ``state/state.db`` — drops the look-alike too, because the level is then the only
    thing distinguishing them. ``skills`` is copied verbatim by ``--clone-all``, so a skill
    carrying its own ``state/state.db`` — a fixture's scratch DB — is user data, exactly as the
    nested ``models/`` case is for the default-root infrastructure set.
    """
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

