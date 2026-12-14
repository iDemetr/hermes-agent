"""A profile home's ``state/`` and ``runtime/`` entries live under their categories, and the
readers and the migration both follow the contract that says so.

``state.db-wal``/``-shm``/``-journal`` are ADJACENT and travel with the database: SQLite resolves
them against the exact database path, which relocates to ``state/``.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

import hermes_home_layout as layout
from hermes_cli.layout_migration import (
    RELOCATED_PROFILE_CATEGORIES,
    adjacent_derived_names,
    category_relocations,
    derived_relocations,
    migrate_category_root,
)
from hermes_constants import get_hermes_db_lock_path, get_hermes_home, get_hermes_home_path

from tests.hermes_cli._relocation_helpers import (
    assert_reader_coverage,
    declared,
    make_profile_home,
    seed_populated_legacy,
)

STATE = "state"
RUNTIME = "runtime"
MOVED_CATEGORIES = (STATE, RUNTIME)


def _declared(name: str) -> str:
    return declared(layout.PROFILE, name, MOVED_CATEGORIES)


def _reader_set() -> dict[str, object]:
    """Every reader this pass repointed, paired with the production callable that resolves it.

    One entry (``spawn-trees``) resolves through ``get_hermes_home_path`` rather than through the
    module that wraps it.
    """
    return {
        # --- state ---------------------------------------------------------------
        "gateway_state.json": lambda: importlib.import_module("gateway.status")._get_runtime_status_path(),
        "channel_directory.json": lambda: importlib.import_module(
            "gateway.channel_directory"
        )._directory_path(),
        "channel_aliases.json": lambda: importlib.import_module(
            "gateway.channel_directory"
        )._aliases_path(),
        "processes.json": lambda: importlib.import_module("tools.process_registry")._checkpoint_path(),
        "sticker_cache.json": lambda: importlib.import_module("gateway.sticker_cache")._resolve_cache_path(),
        "projects.db": lambda: importlib.import_module("hermes_cli.projects_db").projects_db_path(),
        "verification_evidence.db": lambda: importlib.import_module(
            "agent.verification_evidence"
        )._db_path(),
        "response_store.db": lambda: get_hermes_home_path("response_store.db", category=STATE),
        "memory_store.db": lambda: get_hermes_home_path("memory_store.db", category=STATE),
        "mem0.json": lambda: get_hermes_home_path("mem0.json", category=STATE),
        "telemetry": lambda: get_hermes_home_path("telemetry", category=STATE),
        "local-patches.stamp": lambda: importlib.import_module(
            "hermes_cli.update_cmd_fleet_localpatch"
        ).marker_path(),
        "gateway_voice_mode.json": lambda: get_hermes_home_path(
            "gateway_voice_mode.json", category=STATE
        ),
        ".hermes_history": lambda: get_hermes_home_path(".hermes_history", category=STATE),
        "gateway.heartbeat": lambda: importlib.import_module(
            "gateway.shutdown_watchdog"
        ).get_loop_heartbeat_path(),
        "gateway.lifecycle.json": lambda: importlib.import_module(
            "gateway.lifecycle_ledger"
        ).get_lifecycle_sentinel_path(),
        "gateway.start-attestation.json": lambda: importlib.import_module(
            "hermes_cli.gateway_windows"
        )._start_attestation_path(),
        # macOS-only receipt; a Windows home never has one, and the resolver is platform-blind.
        ".gateway-launchd-unsupported": lambda: importlib.import_module(
            "hermes_cli.gateway_launchd"
        )._launchd_unsupported_marker_path(),
        # ``_manifest_path`` takes its home as an argument; ``HERMES_HOME`` IS that home here.
        "gateway_migration.json": lambda: importlib.import_module(
            "hermes_cli.gateway_migrate"
        )._manifest_path(get_hermes_home()),
        # --- runtime -------------------------------------------------------------
        "gateway.pid": lambda: importlib.import_module("gateway.status")._get_pid_path(),
        "gateway.lock": lambda: importlib.import_module("gateway.status")._get_gateway_lock_path(),
        ".backup.lock": lambda: get_hermes_home_path(".backup.lock", category=RUNTIME),
        ".mcp-discovery.lock": lambda: get_hermes_home_path(".mcp-discovery.lock", category=RUNTIME),
        ".sync.lock": lambda: get_hermes_home_path(".sync.lock", category=RUNTIME),
        "sandboxes": lambda: importlib.import_module("tools.environments.base").get_sandbox_dir(),
        "terminal-sessions": lambda: importlib.import_module("hermes_cli.terminal_breadcrumbs")._breadcrumbs_dir(),
        # ``spawn-trees`` resolves through ``get_hermes_home_path``: importing its wrapper trips
        # the ``home_io_guard`` fixture on the machine's own install root.
        "spawn-trees": lambda: get_hermes_home_path("spawn-trees", category=RUNTIME),
        "bot-desktop": lambda: importlib.import_module("tools.bot_desktop.runtime").state_dir(),
        "state.db": lambda: importlib.import_module("hermes_state").default_db_path_for(
            get_hermes_home()
        ),
        ".env": lambda: importlib.import_module("hermes_constants").get_env_path(),
        "auth.json": lambda: importlib.import_module("hermes_cli.auth")._auth_file_path(),
    }

# Contract rows this pass relocates that have no reader in the tree, so the coverage assertion
# needs a name: ``.update_check`` is dead (its live file moved to ``cache/source-checks/``), and
# ``honcho.json`` left with the honcho provider.
_READERLESS = frozenset({".update_check", "honcho.json"})

# ``spawn-ledger.json`` is a DATA-side row (``state/spawn-ledger.json``), not a PROFILE one:
# every reader resolves the data root and neither can enumerate ``profiles/``. Its relocation is
# asserted in ``test_logs_backups_and_data_root_relocation.py``.

_READERS = _reader_set()
# New->legacy ladders: a fresh home resolves the legacy root spelling BY DESIGN, so the
# canonical-resolution test above excludes them (each has a migrated-home equivalent).
_LADDER_READERS = frozenset({"state.db", ".env", "auth.json"})
_RELOCATED = {
    entry.relpath
    for category in MOVED_CATEGORIES
    for entry in category_relocations(layout.PROFILE, category)
}


_DIR_READERS = frozenset({"sandboxes", "terminal-sessions", "spawn-trees", "bot-desktop", "telemetry"})

# ``gateway.status._get_gateway_lock_path`` joins the lock name onto the RESOLVED pid path, so a
# pre-relocation home serves the legacy lock only when the legacy pid file is there too.
_SIBLING_OF = {"gateway.lock": "gateway.pid"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    return make_profile_home(tmp_path, monkeypatch, delenv=("TERMINAL_SANDBOX_DIR",))


def test_every_repointed_reader_covers_every_relocated_entry():
    """The reader list and the relocation list are the same list."""
    assert_reader_coverage(_READERS, _RELOCATED, _READERLESS)


@pytest.mark.parametrize("name", sorted(set(_READERS) - _LADDER_READERS))
def test_a_repointed_reader_resolves_the_contract_path(home, name):
    """The reader's own resolution is the expectation, so a reader that bypassed the helper fails."""
    path = _READERS[name]()
    assert path == home / _declared(name)
    assert get_hermes_home_path(name, category=_category_of(name)) == path


def test_a_ladder_reader_resolves_the_canonical_path_once_migrated(home):
    """The canonical half of the ladder contract, for the three names the test above excludes."""
    for name in sorted(_LADDER_READERS):
        target = home / _declared(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Non-empty: the ``.env`` ladder ignores an empty new spelling.
        target.write_text('{"migrated": "yes"}', encoding="utf-8")
    for name in sorted(_LADDER_READERS):
        assert _READERS[name]() == home / _declared(name)
        assert get_hermes_home_path(name, category=_category_of(name)) == home / _declared(name)


@pytest.mark.parametrize("name", sorted(_READERS))
def test_a_file_still_at_the_old_root_is_still_served(home, name):
    """An upgrade that has not run the migration yet keeps being served from the populated root copy."""
    legacy = seed_populated_legacy(home, name, as_dir=name in _DIR_READERS)
    if name in _SIBLING_OF:
        (home / _SIBLING_OF[name]).write_text("{}", encoding="utf-8")
    assert _READERS[name]() == legacy


def test_an_empty_legacy_directory_does_not_shadow_the_canonical_path(home):
    """A bare directory is scaffolding, not legacy use, so it cannot shadow the canonical path."""
    (home / "sandboxes").mkdir()
    assert _READERS["sandboxes"]() == home / _declared("sandboxes")

# --- The ADJACENT trap: what must NOT move ----------------------------------


def _adjacent_rows() -> tuple[layout.DerivedEntry, ...]:
    """The contract's ADJACENT rows whose base this commit's categories own."""
    return tuple(
        entry
        for entry in layout.derived_entries(layout.PROFILE)
        if entry.category is None and entry.base in layout.root_entries(layout.PROFILE)
    )


def test_the_adjacent_rows_are_declared_and_follow_a_relocated_base():
    """The ADJACENT mechanism holds only if these rows are declared with a ``None`` category."""
    bases = {entry.base for entry in _adjacent_rows()}
    assert bases == {"state.db", "auth.json"}
    for base in bases:
        assert layout.classify(layout.PROFILE, base) == (STATE, f"{STATE}/{base}"), (
            f"{base!r} is ADJACENT but does not relocate into {STATE!r}, "
            "so its companions would have nothing to follow"
        )


def _seed_sidecars(home: Path) -> tuple[Path, ...]:
    """A ``state.db`` with one live WAL/SHM pair beside it at the home root."""
    db = home / "state.db"
    db.write_bytes(b"")
    sidecars = []
    for suffix in ("-wal", "-shm"):
        sidecar = home / f"state.db{suffix}"
        sidecar.write_bytes(b"")
        sidecars.append(sidecar)
    return sidecars


def test_the_adjacent_sidecars_move_with_the_database(home):
    """The sidecars end up beside the database at its new home, and the report says so."""
    sidecars = _seed_sidecars(home)
    assert all(sidecar.is_file() for sidecar in sidecars)

    report = migrate_category_root(home, category=STATE)
    report_runtime = migrate_category_root(home, category=RUNTIME)

    assert not report.conflicts, report.conflicts
    db_new = home / STATE / "state.db"
    assert db_new.is_file(), "the database itself did not reach state/"
    assert str(home / "state.db") in report.moved, report.moved
    for sidecar in sidecars:
        assert not sidecar.exists(), f"{sidecar.name} was left at the root beside nothing"
        assert (db_new.parent / sidecar.name).is_file(), (
            f"{sidecar.name} did not follow the database to state/"
        )
        assert str(sidecar) in report.moved, report.moved
    moved_runtime = (
        set(report_runtime.moved) | set(report_runtime.merged) | set(report_runtime.identical)
    )
    assert not moved_runtime & {str(home / "state.db"), *(str(s) for s in sidecars)}, (
        sorted(moved_runtime)
    )


def test_the_relocatable_state_db_locks_are_moved_by_the_same_pass(home):
    """A ``state.db.<kind>.lock`` sits beside its database and is nevertheless moved into ``state/``."""
    (home / "state.db").write_bytes(b"")
    for kind in ("fts_rebuild", "auto-maintenance", "repair"):
        (home / f"state.db.{kind}.lock").write_text(f"{{\"pid\": {kind}}}", encoding="utf-8")

    report = migrate_category_root(home, category=STATE)

    assert not report.conflicts, report.conflicts
    for kind in ("fts_rebuild", "auto-maintenance", "repair"):
        name = f"state.db.{kind}.lock"
        assert (home / "state" / name).is_file(), f"{name} did not move into state/"
        assert not (home / name).exists(), f"{name} was copied, not moved"
        assert str(home / name) in report.moved, report.moved


def test_the_sidecar_and_the_lock_rows_cannot_be_confused(home):
    """``classify_derived`` is the single decision point: the two rows for one base differ only in category."""
    assert layout.classify_derived(layout.PROFILE, "state.db-wal") == (None, "state.db")
    assert layout.classify_derived(layout.PROFILE, "state.db-shm") == (None, "state.db")
    assert layout.classify_derived(layout.PROFILE, "state.db.auto-maintenance.lock") == (
        STATE,
        "state.db",
    )


def test_a_relocation_list_can_never_name_an_adjacent_entry(home):
    """``derived_relocations`` builds its list from disk, so the filter is what stops a sidecar moving."""
    _seed_sidecars(home)
    for kind in ("fts_rebuild", "auto-maintenance"):
        (home / f"state.db.{kind}.lock").write_text("{}", encoding="utf-8")

    names = {entry.relpath for entry in derived_relocations(home, layout.PROFILE, STATE)}

    assert names == {"state.db.fts_rebuild.lock", "state.db.auto-maintenance.lock"}, names
    assert "state.db-wal" not in names and "state.db-shm" not in names
    assert {n for n in adjacent_derived_names(home)} == {"state.db-wal", "state.db-shm"}


def test_the_db_lock_resolver_honours_the_table_and_the_fallback(home):
    """Three shapes: a relocatable lock, a legacy root copy still served, a foreign database untouched."""
    db = home / "state.db"
    db.write_bytes(b"")

    lock = get_hermes_db_lock_path(db, ".fts_rebuild.lock")
    assert lock == home / STATE / "state.db.fts_rebuild.lock"

    (home / "state.db.fts_rebuild.lock").write_text("{}", encoding="utf-8")
    assert get_hermes_db_lock_path(db, ".fts_rebuild.lock") == home / "state.db.fts_rebuild.lock"

    elsewhere = home / "other.db"
    elsewhere.write_bytes(b"")
    assert get_hermes_db_lock_path(elsewhere, ".repair.lock") == home / "other.db.repair.lock"


def test_an_adjacent_name_is_never_resolvable_through_the_plain_resolver(home):
    """A sidecar asked of the plain resolver is a ``KeyError``, not a path."""
    for name in ("state.db-wal", "state.db-shm", "state.db-journal"):
        with pytest.raises(KeyError, match="ADJACENT"):
            get_hermes_home_path(name, category=STATE)

# --- auth.lock: ADJACENT to its relocated store ------------------------------


def test_auth_lock_is_adjacent_to_its_relocated_store(home):
    """``auth.lock`` is ``auth.json``'s sidecar and follows it into ``state/``; nothing places it alone."""
    assert layout.classify_derived(layout.PROFILE, "auth.lock") == (None, "auth.json")
    assert layout.classify(layout.PROFILE, "auth.lock") is None, (
        "auth.lock is a DERIVED name; a placement row for it would contradict the adjacency rule"
    )
    (home / "auth.json").write_text("{}", encoding="utf-8")
    (home / "auth.lock").write_text(" ", encoding="utf-8")
    assert "auth.lock" not in {entry.relpath for entry in derived_relocations(home, layout.PROFILE, RUNTIME)}
    assert "auth.lock" not in {entry.relpath for entry in category_relocations(layout.PROFILE, RUNTIME)}

    report_runtime = migrate_category_root(home, category=RUNTIME)
    assert (home / "auth.lock").is_file(), (
        "an ADJACENT lock was moved by a pass that is not its base's"
    )
    assert not set(report_runtime.moved) & {str(home / "auth.lock")}, report_runtime.moved

    report = migrate_category_root(home, category=STATE)
    assert (home / STATE / "auth.json").is_file(), "the store itself did not reach state/"
    assert (home / STATE / "auth.lock").is_file(), "the lock did not follow its store to state/"
    assert not (home / "auth.lock").exists(), "the lock was copied, not moved"
    assert str(home / "auth.lock") in report.moved, report.moved

# --- .hermes-update-in-progress: pinned at the DATA root ---------------------

_UPDATE_MARKER = ".hermes-update-in-progress"


def test_the_update_marker_is_pinned_at_the_DATA_root_and_the_migration_refuses_it(home):
    """Pinned on the DATA side: nine non-Python owners read the marker at the home root, so a
    relocation would give ``hermes update`` and the desktop updater different lock files.
    """
    names = (_UPDATE_MARKER, f"{_UPDATE_MARKER}.mutex")
    relocated = {
        side: {entry.relpath for entry in category_relocations(side, None)}
        for side in (layout.PROFILE, layout.DATA)
    }

    for name in names:
        assert name in layout.identity_files(layout.DATA), (
            f"{name!r} is read at the data root by owners outside Python, so it is pinned"
        )
        assert name not in layout.identity_files(layout.PROFILE), (
            f"{name!r} is not a PROFILE identity file: every owner resolves the data root"
        )
        for side in (layout.PROFILE, layout.DATA, layout.INSTALL):
            assert name not in layout.root_entries(side), (
                f"{name!r} cannot be both pinned and placed on {side}; the placement row is the contradiction"
            )
        assert layout.classify(layout.DATA, name) == ("identity", name)
        assert name not in relocated[layout.PROFILE]
        assert name not in relocated[layout.DATA]
        with pytest.raises(KeyError):
            get_hermes_home_path(name, category=STATE)

    assert importlib.import_module("hermes_cli.update_lock").update_marker_path() == home / _UPDATE_MARKER

    (home / _UPDATE_MARKER).write_text("4242\n0\n", encoding="utf-8")
    report = migrate_category_root(home, category=STATE)
    assert (home / _UPDATE_MARKER).is_file(), "the update lock was relocated out from under nine owners"
    assert str(home / _UPDATE_MARKER) not in set(report.moved) | set(report.merged) | set(report.identical)


def test_the_spawn_ledger_resolves_to_the_data_root_state_path(home):
    """The ledger resolves under the data root's ``state/``, not under any profile."""
    from hermes_cli import process_identity

    profile = home / "profiles" / "research"
    profile.mkdir(parents=True, exist_ok=True)

    resolved = process_identity._ledger_path()
    assert resolved == home / STATE / "spawn-ledger.json"
    assert not resolved.is_relative_to(profile)
    assert layout.classify(layout.PROFILE, "spawn-ledger.json") is None
    assert layout.classify(layout.DATA, "spawn-ledger.json") == (STATE, f"{STATE}/spawn-ledger.json")

# --- The migration itself ---------------------------------------------------


def _seed_category(home: Path, category: str) -> list[str]:
    """Populate every root entry the contract places under *category*; return their names."""
    names = []
    for entry in category_relocations(layout.PROFILE, category):
        src = home / entry.relpath
        src.parent.mkdir(parents=True, exist_ok=True)
        if entry.merge == "unit":
            src.mkdir()
            (src / "payload.json").write_text(entry.relpath, encoding="utf-8")
        else:
            src.write_text(f"contents of {entry.relpath}", encoding="utf-8")
        names.append(entry.relpath)
    return names


@pytest.mark.parametrize("category", MOVED_CATEGORIES)
def test_the_migration_moves_a_populated_tree_and_is_idempotent(home, category):
    """A populated tree lands under its declared destinations and a second run changes nothing."""
    seeded = _seed_category(home, category)
    assert seeded, "nothing to move: the expectation below would be vacuous"

    first = migrate_category_root(home, category=category)

    assert not first.conflicts, first.conflicts
    assert first.changed
    for name in seeded:
        assert (home / _declared(name)).exists(), f"{name} did not reach its declared home"
        assert not (home / name).exists(), f"{name} was copied, not moved"

    second = migrate_category_root(home, category=category)
    assert not second.changed
    assert not second.moved and not second.merged and not second.identical


def test_a_home_with_no_relocated_entries_is_left_untouched(home):
    """The steady state: nothing moved, nothing created, no category materialised."""
    before = sorted(p.name for p in home.iterdir())

    report = migrate_category_root(home, category=STATE)

    assert not report.changed
    assert not report.conflicts, report.conflicts
    assert sorted(p.name for p in home.iterdir()) == before
    assert not (home / STATE).exists() and not (home / RUNTIME).exists()


def test_the_migration_refuses_a_pinned_identity_file(home, monkeypatch):
    """The one unrecoverable breakage: sweeping up a pinned identity file unlists the profile, so the guard raises."""
    pinned = layout.identity_files(layout.PROFILE)
    assert "config.yaml" in pinned
    assert "state.db" not in pinned, "state.db relocates now; it must not be the refusal probe"

    monkeypatch.setitem(layout.PROFILE_ROOT_ENTRIES, "config.yaml", f"{STATE}/config.yaml")
    with pytest.raises(ValueError, match="config.yaml"):
        category_relocations(layout.PROFILE, STATE)
    with pytest.raises(ValueError, match="config.yaml"):
        migrate_category_root(home, category=STATE)


def test_a_live_lock_the_destination_already_has_is_never_replaced(home):
    """A destination lock is never replaced: a date merge would leave two holders each believing it holds the lock."""
    (home / "state.db").write_bytes(b"")
    (home / "state.db.fts_rebuild.lock").write_text('{"pid": 1}', encoding="utf-8")
    kept = home / STATE
    kept.mkdir()
    (kept / "state.db.fts_rebuild.lock").write_text('{"pid": 2}', encoding="utf-8")

    report = migrate_category_root(home, category=STATE)

    surviving = (kept / "state.db.fts_rebuild.lock").read_text(encoding="utf-8")
    assert surviving == '{"pid": 2}', "the destination's lock was replaced out from under its holder"
    assert not (home / "state.db.fts_rebuild.lock").exists()
    assert not report.conflicts, report.conflicts


def test_the_relocation_lists_are_derived_from_the_contract_not_written_out(home):
    """The lists are derived from the contract, so a new row cannot relocate a file no reader was repointed for."""
    from hermes_cli import layout_migration

    for category in MOVED_CATEGORIES:
        for entry in category_relocations(layout.PROFILE, category):
            assert entry.relpath in layout.root_entries(layout.PROFILE)
            assert layout.classify(layout.PROFILE, entry.relpath)[0] == category
    for entry in derived_relocations(home, layout.PROFILE, None):
        derived = layout.classify_derived(layout.PROFILE, entry.relpath)
        assert derived is not None and derived[0] is not None
        assert entry.merge == "destination-wins", "a derived row is a lock; a date merge breaks a holder"
    assert set(RELOCATED_PROFILE_CATEGORIES) >= set(MOVED_CATEGORIES)
    assert set(RELOCATED_PROFILE_CATEGORIES) <= set(layout.category_names(layout.PROFILE))
    assert layout_migration.RELOCATED_PROFILE_CATEGORIES[0] == "cache"


def _category_of(name: str) -> str:
    resolved = layout.classify(layout.PROFILE, name)
    assert resolved is not None
    return resolved[0]

# --- pending-messages: a missed legacy read is a lost user message ----------

# The category spells a hyphen where the entry has an underscore, so this row RENAMES: the root
# spelling is ``misplaced`` and the write side must never recreate it.
_SPOOL_ENTRY = "pending_messages"


def _spool_home(home: Path) -> Path:
    """Where the contract puts the shutdown spool, read back off the table."""
    resolved = layout.classify(layout.PROFILE, _SPOOL_ENTRY)
    assert resolved is not None, f"{_SPOOL_ENTRY!r} is no longer a placed home-root entry"
    return home / resolved[1]


def _pending_payload(text: str, session_id: str = "20260930_120000_spool") -> dict:
    """A payload shaped like ``flush_pending_to_file`` writes, plus the ``session_id`` a real one lacks."""
    return {
        "session_key": f"agent:main:cli:{session_id}",
        "reason": "shutdown",
        "ts": 1759243200,
        "data": {"text": text, "session_id": session_id},
    }


class _RecordingDB:
    """The single method ``_recover_one_payload`` needs."""

    def __init__(self):
        self.appended: list[tuple[str, str, str]] = []

    def append_message(self, *, session_id, role, content, timestamp=None):
        self.appended.append((session_id, role, content))


def test_a_flush_payload_lands_under_the_pending_messages_category(home):
    """The flush lands in the lazy category, and resolving that path does not create it."""
    flush = importlib.import_module("gateway.shutdown_flush")
    canonical = _spool_home(home)
    assert "pending-messages" in layout.lazy_categories(layout.PROFILE)
    assert canonical.name != _SPOOL_ENTRY, "the contract no longer relocates this entry"
    assert not canonical.exists(), "resolving the spool must not create its category"

    assert flush.flush_pending_to_file({"agent:main:cli:x": "the only surviving copy"}) == 1

    assert [path.name for path in canonical.glob("*.json")], "the payload missed the category"
    assert not (home / _SPOOL_ENTRY).exists(), "a write recreated the root spelling"


def test_a_payload_left_at_the_legacy_root_spelling_is_still_recovered(home):
    """The read side also consults the pre-relocation directory, so a legacy payload is still recovered."""
    flush = importlib.import_module("gateway.shutdown_flush")
    legacy = home / _SPOOL_ENTRY
    legacy.mkdir()
    (legacy / "pending-legacy.json").write_text(
        json.dumps(_pending_payload("written before the move")), encoding="utf-8"
    )

    db = _RecordingDB()
    assert flush.recover_pending_to_db(session_db=db) == 1

    assert db.appended == [("20260930_120000_spool", "user", "written before the move")]
    assert not (legacy / "pending-legacy.json").exists(), "the payload is left to be replayed"


def test_a_legacy_payload_is_recovered_exactly_once_even_beside_a_live_spool(home):
    """A legacy payload beside a live spool is still recovered, exactly once."""
    flush = importlib.import_module("gateway.shutdown_flush")
    canonical = _spool_home(home)
    canonical.mkdir(parents=True)
    (canonical / "pending-new.json").write_text(
        json.dumps(_pending_payload("after the move")), encoding="utf-8"
    )
    legacy = home / _SPOOL_ENTRY
    legacy.mkdir()
    (legacy / "pending-old.json").write_text(
        json.dumps(_pending_payload("before the move")), encoding="utf-8"
    )

    db = _RecordingDB()
    assert flush.recover_pending_to_db(session_db=db) == 2

    assert sorted(content for _session_id, _role, content in db.appended) == [
        "after the move",
        "before the move",
    ]
    assert flush.recover_pending_to_db(session_db=_RecordingDB()) == 0, "a payload was replayed twice"
    assert not (home / _SPOOL_ENTRY).exists(), "the drained root spelling is still left behind"
