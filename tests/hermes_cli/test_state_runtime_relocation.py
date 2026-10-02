"""A profile home's ``state/`` and ``runtime/`` entries live under their categories, and the
readers and the migration both follow the contract that says so.

This is the same contract ``test_cache_relocation.py`` proves for ``cache/``, and the extra
danger of these two categories is what makes the difference worth a file of its own. ``state/``
holds databases and ``runtime/`` holds locks, and the contract draws one line between them:

* a ``state.db.<kind>.lock`` is RELOCATABLE and moves into ``state/`` — its holder creates the
  file, its content is a holder record that means nothing once the holder is gone, and it guards
  work rather than the database image;
* a ``state.db-wal``/``-shm``/``-journal`` is ADJACENT and must never move, because SQLite
  resolves those against the EXACT database path and ``state.db`` is pinned to the home root.
  One of them moving is a corrupted database, not a stray file.

Those two halves are asserted together below rather than in separate files: a test suite that
proves only the first would pass just as happily on a mover that swept the sidecars up.

Every expectation is built from ``hermes_home_layout`` via ``classify``/``classify_derived``,
never from a literal. A test that spelled the expected path out would keep passing after the
contract changed the destination, which is precisely the drift this file exists to catch.
"""

from __future__ import annotations

import importlib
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
from hermes_constants import get_hermes_db_lock_path, get_hermes_home_path

STATE = "state"
RUNTIME = "runtime"
MOVED_CATEGORIES = (STATE, RUNTIME)


def _declared(name: str) -> str:
    """The category-relative home the contract gives the home-root entry *name*."""
    resolved = layout.classify(layout.PROFILE, name)
    assert resolved is not None and resolved[0] in MOVED_CATEGORIES, (
        f"{name!r} is not a {MOVED_CATEGORIES!r} entry; the expectation below would be vacuous"
    )
    return resolved[1]


def _reader_set() -> dict[str, object]:
    """Every reader this change repointed, paired with the production callable that resolves it.

    The pair IS the contract. If a reader starts spelling its own path again, the parametrised
    body below fails because the real function and the table disagree — which is the only
    reliable way to catch a missed reader, since a missed reader is a file that keeps looking in
    the old place and produces no error anywhere.

    One entry (``spawn-trees``) is the exception and says so at its row: it resolves through
    ``get_hermes_home_path`` rather than through the module that wraps it.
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
        "honcho.json": lambda: importlib.import_module(
            "plugins.memory.honcho.client"
        ).honcho_config_path(),
        "mem0.json": lambda: get_hermes_home_path("mem0.json", category=STATE),
        "telemetry": lambda: get_hermes_home_path("telemetry", category=STATE),
        "local-patches.stamp": lambda: importlib.import_module(
            "hermes_cli.update_cmd_fleet_localpatch"
        ).marker_path(),
        "gateway_voice_mode.json": lambda: get_hermes_home_path(
            "gateway_voice_mode.json", category=STATE
        ),
        ".hermes_history": lambda: get_hermes_home_path(".hermes_history", category=STATE),
        ".migrated-from-root.json": lambda: get_hermes_home_path(
            ".migrated-from-root.json", category=STATE
        ),
        # --- runtime -------------------------------------------------------------
        "gateway.pid": lambda: importlib.import_module("gateway.status")._get_pid_path(),
        "gateway.lock": lambda: importlib.import_module("gateway.status")._get_gateway_lock_path(),
        ".backup.lock": lambda: get_hermes_home_path(".backup.lock", category=RUNTIME),
        ".mcp-discovery.lock": lambda: get_hermes_home_path(".mcp-discovery.lock", category=RUNTIME),
        ".sync.lock": lambda: get_hermes_home_path(".sync.lock", category=RUNTIME),
        "sandboxes": lambda: importlib.import_module("tools.environments.base").get_sandbox_dir(),
        "terminal-sessions": lambda: importlib.import_module("hermes_cli.terminal_breadcrumbs")._breadcrumbs_dir(),
        # ``spawn-trees`` is the one entry whose production function this file does NOT
        # call: its reader (``tui_gateway.server._spawn_trees_root``) is a two-line wrapper
        # around this same resolver call plus its own ``mkdir``, and importing that module
        # under this session's ``tests/home_io_guard.py`` fixture refuses the import outright
        # -- ``tui_gateway.server`` -> ``agent.process_bootstrap`` -> ``hermes_bootstrap``
        # -> ``pm.environments.activate_dependencies`` -> ``get_install_root_dir`` ->
        # ``_is_hermes_checkout``, which stats ``<install root>/hermes_constants.py``. On the
        # default install that root IS the guarded home (``%LOCALAPPDATA%\hermes``, or
        # ``~/.hermes``), so the tripwire fires on the machine's own layout rather than on
        # anything the test did. Asserting through the resolver keeps the contract assertion
        # whole; what it gives up is the wrapper's own ``mkdir``, which touches nothing but the
        # home this fixture made. Widening the guard's prefix allowlist instead would have to
        # exempt the whole install root to get past ``installs/``, which is the guarded home
        # itself, so the resolver is the cheaper of the two.
        "spawn-trees": lambda: get_hermes_home_path("spawn-trees", category=RUNTIME),
        "bot-desktop": lambda: importlib.import_module("tools.bot_desktop.runtime").state_dir(),
    }


# Contract rows this pass relocates that have NO reader anywhere in the tree, so no reader was
# repointed and the two-directional coverage assertion below needs a name. Kept as an explicit,
# non-empty, individually-justified set rather than a subtraction: a set that can absorb any
# leftover would stop catching anything.
#
# ``.update_check`` is a DEAD row. The previous commit (9ab8b91) repointed the live file to
# ``cache/source-checks/<install-id>.json`` (``hermes_cli.source_check.check_for_updates``), which is
# the cache category's row for it, and left this one behind. ``grep -r '.update_check'`` over the
# tree finds only the contract, two transfer lists and tests that seed the dead name. It is
# reported rather than deleted: the contract is not this commit's to prune, and a row with no
# writer is harmless to move.
_READERLESS = frozenset({".update_check"})

_READERS = _reader_set()
_RELOCATED = {
    entry.relpath
    for category in MOVED_CATEGORIES
    for entry in category_relocations(layout.PROFILE, category)
}


_DIR_READERS = frozenset({"sandboxes", "terminal-sessions", "spawn-trees", "bot-desktop", "telemetry"})

# ``gateway.status._get_gateway_lock_path`` joins the lock name onto the RESOLVED pid path, because
# the two are siblings the gateway itself depends on. So a pre-relocation home serves the legacy
# lock only if the legacy pid file is there too -- which is exactly what such a home has, and the
# pairing is the point rather than an inconvenience.
_SIBLING_OF = {"gateway.lock": "gateway.pid"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A profile home the process actually resolves, with an identity marker on it."""
    root = tmp_path / "profile"
    root.mkdir()
    (root / "config.yaml").write_text("telemetry: {}\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(root))
    # The sandbox reader honours this override; a machine that sets it would otherwise send the
    # expectation to a path the home fixture never made.
    monkeypatch.delenv("TERMINAL_SANDBOX_DIR", raising=False)
    return root


def test_every_repointed_reader_covers_every_relocated_entry():
    """The reader list and the relocation list are the same list.

    A relocated entry with no reader in this file is an entry whose data would be moved out from
    under code still looking at the root, and a reader for a name the table dropped is a reader
    whose file silently stopped being found. Both are the same bug, so they are asserted
    together: neither set may gain a member the other lacks.
    """
    assert set(_READERS) | _READERLESS == _RELOCATED, (
        f"uncovered: {sorted(_RELOCATED - set(_READERS) - _READERLESS)}, "
        f"orphaned: {sorted(set(_READERS) - _RELOCATED)}"
    )


@pytest.mark.parametrize("name", sorted(_READERS))
def test_a_repointed_reader_resolves_the_contract_path(home, name):
    """The reader's own resolution IS the expectation — read back through the same helper the
    reader uses, so a reader that bypassed the helper cannot pass."""
    path = _READERS[name]()
    assert path == home / _declared(name)
    assert get_hermes_home_path(name, category=_category_of(name)) == path


@pytest.mark.parametrize("name", sorted(_READERS))
def test_a_file_still_at_the_old_root_is_still_served(home, name):
    """The upgrade case: the home has not been migrated yet.

    The fallback has to answer for FILES as well as directories, and under the same emptiness
    rule ``get_hermes_dir`` already uses — a populated legacy path keeps being read, an empty
    stub never shadows the canonical one. Without this an upgrade that lands before the
    migration strands every state and runtime file on the machine.
    """
    legacy = home / name
    legacy.parent.mkdir(parents=True, exist_ok=True)
    if name in _DIR_READERS:
        legacy.mkdir()
        (legacy / "carried-over").write_text("x", encoding="utf-8")
    else:
        legacy.write_text('{"carried": "over"}', encoding="utf-8")
    if name in _SIBLING_OF:
        (home / _SIBLING_OF[name]).write_text("{}", encoding="utf-8")
    assert _READERS[name]() == legacy


def test_an_empty_legacy_directory_does_not_shadow_the_canonical_path(home):
    """The #27602 rule, restated here: a bare directory is scaffolding, not legacy use. Served
    from it, the canonical path would be ignored because of a stub that holds nothing."""
    (home / "sandboxes").mkdir()
    assert _READERS["sandboxes"]() == home / _declared("sandboxes")


# ---------------------------------------------------------------------------
# The ADJACENT trap: what must NOT move, and the contrast with what must
# ---------------------------------------------------------------------------


def _adjacent_rows() -> tuple[layout.DerivedEntry, ...]:
    """The contract's ADJACENT rows whose base this commit's categories own."""
    return tuple(
        entry
        for entry in layout.derived_entries(layout.PROFILE)
        if entry.category is None and entry.base in layout.identity_files(layout.PROFILE)
    )


def test_the_adjacent_rows_are_declared_and_base_on_a_pinned_file():
    """Guards the guard: the ADJACENT mechanism only means anything if the sidecar rows are
    actually in the derived table with a ``None`` category. ``state.db`` and ``auth.json`` are
    both PINNED, which is the whole reason their companions may not move — an ADJACENT row whose
    base is free to relocate would be a rule protecting a file that is not there."""
    bases = {entry.base for entry in _adjacent_rows()}
    assert "state.db" in bases
    assert "auth.json" in bases
    for base in bases:
        assert base in layout.identity_files(layout.PROFILE), (
            f"{base!r} is ADJACENT but not pinned, so its companions would have nothing to follow"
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


def test_the_adjacent_sidecars_are_not_moved_by_the_migration(home):
    """The real assertion, on a real filesystem: the sidecars are still beside the database after
    the pass has run, and the pass says in its own report that it refused them.

    Both halves matter. The file check is the behaviour; the report check is what makes the
    refusal auditable rather than an absence, and it is what a future change that widened the
    derived filter would break loudly instead of quietly.
    """
    sidecars = _seed_sidecars(home)
    assert all(sidecar.is_file() for sidecar in sidecars)

    report = migrate_category_root(home, category=STATE)
    report_runtime = migrate_category_root(home, category=RUNTIME)

    for sidecar in sidecars:
        assert sidecar.is_file(), f"{sidecar.name} was moved; SQLite resolves it against the exact db path"
    assert (home / "state.db").is_file(), "the pinned database itself must not move either"
    for report_one in (report, report_runtime):
        moved = set(report_one.moved) | set(report_one.merged) | set(report_one.identical)
        assert not moved & {str(s) for s in sidecars}, sorted(moved)
        assert any(sidecar.name in kept for kept in report_one.kept), report_one.kept


def test_the_relocatable_state_db_locks_are_moved_by_the_same_pass(home):
    """The contrast, asserted in the same vocabulary as the test above: a ``state.db.<kind>.lock``
    sits beside its database too, and the contract nevertheless says it moves.

    Two locks of the kinds the tree actually writes — ``fts_rebuild`` from
    ``hermes_state_common.fts_rebuild_admission`` and ``auto-maintenance`` from
    ``hermes_state_repair._try_acquire_auto_maintenance_lock`` — because a pattern row that no
    writer produces would be a relocation nothing exercises.
    """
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
    """``classify_derived`` is the single decision point, and the two rows for one base differ
    only in their category. If the match order ever flipped — the ``.lock`` row ahead of the
    ``-wal`` row — the sidecar check above would start failing, and this says so up front rather
    than leaving a reader to work out which of the two rules is load-bearing."""
    assert layout.classify_derived(layout.PROFILE, "state.db-wal") == (None, "state.db")
    assert layout.classify_derived(layout.PROFILE, "state.db-shm") == (None, "state.db")
    assert layout.classify_derived(layout.PROFILE, "state.db.auto-maintenance.lock") == (
        STATE,
        "state.db",
    )


def test_a_relocation_list_can_never_name_an_adjacent_entry(home):
    """The structural half of the trap, asserted directly.

    ``derived_relocations`` builds its list from what is on disk, so the only thing standing
    between a ``state.db-wal`` and a move is the filter. This asserts the filter, on the real
    seeded sidecars, rather than asserting the absence of a move — so a future edit that widens
    it fails here whether or not a home happens to carry the file.
    """
    _seed_sidecars(home)
    for kind in ("fts_rebuild", "auto-maintenance"):
        (home / f"state.db.{kind}.lock").write_text("{}", encoding="utf-8")

    names = {entry.relpath for entry in derived_relocations(home, layout.PROFILE, STATE)}

    assert names == {"state.db.fts_rebuild.lock", "state.db.auto-maintenance.lock"}, names
    assert "state.db-wal" not in names and "state.db-shm" not in names
    assert {n for n in adjacent_derived_names(home)} == {"state.db-wal", "state.db-shm"}


def test_the_db_lock_resolver_honours_the_table_and_the_fallback(home):
    """``get_hermes_db_lock_path`` is the one resolver that has to honour both halves of the
    derived table, because a database can be opened at any path. Three claims, one per shape:
    a relocatable lock for THIS home's ``state.db`` goes under ``state/``; a root copy that has
    not been migrated is still served; and a lock for a database that is not this home's stays
    beside it, because a home the contract does not describe has no row to obey.
    """
    db = home / "state.db"
    db.write_bytes(b"")

    lock = get_hermes_db_lock_path(db, ".fts_rebuild.lock")
    assert lock == home / STATE / "state.db.fts_rebuild.lock"

    # A home that has not been migrated keeps being served from the root copy.
    (home / "state.db.fts_rebuild.lock").write_text("{}", encoding="utf-8")
    assert get_hermes_db_lock_path(db, ".fts_rebuild.lock") == home / "state.db.fts_rebuild.lock"

    # Another home, another database: nothing in this contract covers it, so nothing moves.
    elsewhere = home / "other.db"
    elsewhere.write_bytes(b"")
    assert get_hermes_db_lock_path(elsewhere, ".repair.lock") == home / "other.db.repair.lock"


def test_an_adjacent_name_is_never_resolvable_through_the_plain_resolver(home):
    """``get_hermes_home_path`` is the resolver every reader uses, so it is also the one place a
    future reader could ask for a sidecar. That ask is a ``KeyError``, not a path: a sidecar
    resolved to a new home would be a corrupted database, and the contract's answer to
    "where does ``state.db-wal`` go" is "wherever its database is", which is not expressible as
    a category."""
    for name in ("state.db-wal", "state.db-shm", "state.db-journal"):
        with pytest.raises(KeyError, match="ADJACENT"):
            get_hermes_home_path(name, category=STATE)


# ---------------------------------------------------------------------------
# auth.lock: the one entry this commit concluded was wrongly declared relocatable
# ---------------------------------------------------------------------------


def test_auth_lock_is_adjacent_to_its_pinned_store(home):
    """``auth.lock`` is ``auth_path.with_suffix(".lock")``, so its base is ``auth.json`` — which
    identity detection PINS to the home root. Every argument the ``state.db`` sidecars get applies
    to it, and the pre-commit table contradicted its own prose: the row said ``runtime/`` while
    the comment above it said "a profile's beside its own ``auth.json``".

    It is therefore ADJACENT. Concretely, in both directions: the contract does not place it, and
    the pass that would have moved it refuses to name it.
    """
    assert layout.classify_derived(layout.PROFILE, "auth.lock") == (None, "auth.json")
    assert layout.classify(layout.PROFILE, "auth.lock") is None, (
        "auth.lock is a DERIVED name; a placement row for it is the contradiction this commit removed"
    )
    (home / "auth.lock").write_text(" ", encoding="utf-8")
    assert "auth.lock" not in {entry.relpath for entry in derived_relocations(home, layout.PROFILE, RUNTIME)}
    assert "auth.lock" not in {entry.relpath for entry in category_relocations(layout.PROFILE, RUNTIME)}

    report = migrate_category_root(home, category=RUNTIME)
    assert (home / "auth.lock").is_file(), "an ADJACENT lock was moved away from the store it guards"
    assert not set(report.moved) & {str(home / "auth.lock")}, report.moved


# ---------------------------------------------------------------------------
# .hermes-update-in-progress: a cross-language constant this table may not move
# ---------------------------------------------------------------------------

_UPDATE_MARKER = ".hermes-update-in-progress"


def test_the_update_marker_is_pinned_at_the_root_and_the_migration_refuses_it(home):
    """The one entry in this pass that had to be UN-relocated, for a reason no table row can carry.

    The marker is the single concurrency guard for every update entrypoint, and four
    non-Python owners read it at the home root and never consult this contract: the Electron
    desktop (``update-marker.ts``, ``remote-lifecycle.ts``, ``managed-ssh-update.ts``), the
    Tauri updater (``paths.rs::update_in_progress_marker`` plus twelve sites in
    ``update.rs``), and ``scripts/desktop-update/{posix.sh,windows.ps1}``. Placing it under
    ``state/`` from Python alone therefore did not move the guard — it split it in two, and a
    Python updater and a desktop updater would each have held "the" lock at once.

    Asserted in the same three directions as the ``auth.lock`` case above, so a future
    relocation proposal fails here on the contract rather than in a race nobody would
    reproduce: the names are pinned (and not placed), the relocation lists cannot name them,
    and the one Python reader still resolves to the home root.
    """
    names = (_UPDATE_MARKER, f"{_UPDATE_MARKER}.mutex")
    relocated = {entry.relpath for entry in category_relocations(layout.PROFILE, None)}

    for name in names:
        assert name in layout.identity_files(layout.PROFILE), (
            f"{name!r} is read at the home root by owners outside Python, so it is pinned"
        )
        assert name not in layout.root_entries(layout.PROFILE), (
            f"{name!r} cannot be both pinned and placed; the placement row is the contradiction"
        )
        assert layout.classify(layout.PROFILE, name) == ("identity", name)
        assert name not in relocated
        with pytest.raises(KeyError):
            get_hermes_home_path(name, category=STATE)

    assert importlib.import_module("hermes_cli.update_lock").update_marker_path() == home / _UPDATE_MARKER

    # And on the filesystem: a marker sitting at the root is left exactly there.
    (home / _UPDATE_MARKER).write_text("4242\n0\n", encoding="utf-8")
    report = migrate_category_root(home, category=STATE)
    assert (home / _UPDATE_MARKER).is_file(), "the update lock was relocated out from under four owners"
    assert str(home / _UPDATE_MARKER) not in set(report.moved) | set(report.merged) | set(report.identical)


# ---------------------------------------------------------------------------
# The migration itself
# ---------------------------------------------------------------------------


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
    """A populated old tree lands under the contract's destinations, the sources are drained,
    and a second run changes nothing — the drained source is the marker, because a marker would
    itself be a home-root entry this series' validator reports as undeclared."""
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
    """The steady state every later start pays for: one probe per entry, nothing moved, nothing
    created. A migration that materialised a lazy ``state/``/``runtime/`` on the way would teach
    users to look in an empty place."""
    before = sorted(p.name for p in home.iterdir())

    report = migrate_category_root(home, category=STATE)

    assert not report.changed
    assert not report.conflicts, report.conflicts
    assert sorted(p.name for p in home.iterdir()) == before
    assert not (home / STATE).exists() and not (home / RUNTIME).exists()


def test_the_migration_refuses_a_pinned_identity_file(home, monkeypatch):
    """The one rule whose breakage is unrecoverable, and the reason ``state.db``'s sidecars matter
    at all. ``config.yaml``, ``state.db`` and the rest are what identity detection reads to answer
    "is this a Hermes home" and "is this a live profile". A migration that swept one up would make
    the profile stop being listed, served and resolvable with ``-p`` — silently, on the first start
    after the update, with no error anywhere. So the guard is a raise, not a filtered row."""
    pinned = layout.identity_files(layout.PROFILE)
    assert "state.db" in pinned

    monkeypatch.setitem(layout.PROFILE_ROOT_ENTRIES, "state.db", f"{STATE}/state.db")
    with pytest.raises(ValueError, match="state.db"):
        category_relocations(layout.PROFILE, STATE)
    with pytest.raises(ValueError, match="state.db"):
        migrate_category_root(home, category=STATE)


def test_a_live_lock_the_destination_already_has_is_never_replaced(home):
    """The merge mode a derived lock gets, asserted on behaviour rather than on a comment.

    A date merge would unlink the destination and rename the source into its place: a NEW inode
    while the process holding the old one still holds its advisory lock, so two processes would
    each conclude they had exclusive access. The destination's lock therefore stays, and the
    source copy is dropped — its bytes are a holder record that means nothing once the holder is
    gone.
    """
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
    """Guards the reader-coverage assertion above: if either list ever became a literal, a
    contract row added for a new subsystem would relocate a file no reader had been repointed for,
    and the coverage assertion would be checking a list nobody maintains."""
    from hermes_cli import layout_migration

    for category in MOVED_CATEGORIES:
        for entry in category_relocations(layout.PROFILE, category):
            assert entry.relpath in layout.root_entries(layout.PROFILE)
            assert layout.classify(layout.PROFILE, entry.relpath)[0] == category
    for entry in derived_relocations(home, layout.PROFILE, None):
        derived = layout.classify_derived(layout.PROFILE, entry.relpath)
        assert derived is not None and derived[0] is not None
        assert entry.merge == "destination-wins", "a derived row is a lock; a date merge breaks a holder"
    # Every category the whole-home pass runs is one whose readers this series repointed; the
    # categories nobody has taken yet must not be in it.
    assert set(RELOCATED_PROFILE_CATEGORIES) >= set(MOVED_CATEGORIES)
    assert set(RELOCATED_PROFILE_CATEGORIES) <= set(layout.category_names(layout.PROFILE))
    assert layout_migration.RELOCATED_PROFILE_CATEGORIES[0] == "cache"


def _category_of(name: str) -> str:
    resolved = layout.classify(layout.PROFILE, name)
    assert resolved is not None
    return resolved[0]
