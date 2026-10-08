"""A profile home's ``state/`` and ``runtime/`` entries live under their categories, and the
readers and the migration both follow the contract that says so.

This is the same contract ``test_cache_relocation.py`` proves for ``cache/``, and the extra
danger of these two categories is what makes the difference worth a file of its own. ``state/``
holds databases and ``runtime/`` holds locks, and the contract draws one line between them:

* a ``state.db.<kind>.lock`` is RELOCATABLE and moves into ``state/`` — its holder creates the
  file, its content is a holder record that means nothing once the holder is gone, and it guards
  work rather than the database image;
* a ``state.db-wal``/``-shm``/``-journal`` is ADJACENT and travels WITH the database,
  because SQLite resolves those against the EXACT database path and ``state.db`` itself
  relocates to ``state/``. A sidecar left behind is a corrupted database, not a stray file.

Those two halves are asserted together below rather than in separate files: a test suite that
proves only the first would pass just as happily on a mover that swept the sidecars up.

Every expectation is built from ``hermes_home_layout`` via ``classify``/``classify_derived``,
never from a literal. A test that spelled the expected path out would keep passing after the
contract changed the destination, which is precisely the drift this file exists to catch.

The ``pending-messages`` section at the end is the one entry where the write side and the read
side must resolve DIFFERENTLY, and it is the reason it is here rather than in a file of its own:
the category is lazy, the row renames the entry (underscore -> hyphen), and a shutdown spool is
the only thing in this series whose missed read is a lost user message rather than a stale cache.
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
        # The gateway's own liveness/shutdown evidence, declared in one commit that repointed
        # every reader to resolve by NAME. Each is a private resolver with a ``home=None``
        # default, so calling it here is what production does.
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
        # ``_manifest_path`` is the one reader here that takes its home as an argument rather
        # than resolving the process's own: the manifest belongs to the DEFAULT profile and
        # every call site passes ``plan.default_home``. Under this fixture ``HERMES_HOME`` IS
        # that home, so the argument is what the call site would supply.
        "gateway_migration.json": lambda: importlib.import_module(
            "hermes_cli.gateway_migrate"
        )._manifest_path(get_hermes_home()),
        # NOT a reader of a relocated name any more: ``.migrated-from-root.json`` left
        # ``PROFILE_ROOT_ENTRIES`` and is now an UNMANAGED entry (``hermes_home_layout``), so
        # ``category_relocations`` no longer offers it and listing it here would fail the
        # two-directional coverage assertion below as an orphan. It has no reader on
        # this branch — the default-profile move that brings one is not here — but the
        # reader that move adds takes the profile root directly and deliberately does not go
        # through the contract: it runs before any layout resolution and must not be able to
        # raise. ``test_home_layout_contract.py`` is where that arrangement is asserted.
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
        # Ladders: these three unpinned in the same commit that repointed every reader to a
        # new->legacy ladder, so on a fresh home they resolve the LEGACY root spelling (a fresh
        # home keeps writing the root copy until the migration moves it) and on a migrated home
        # the canonical one. The legacy half is covered by the generic legacy-served test
        # below; the canonical half by
        # ``test_a_ladder_reader_resolves_the_canonical_path_once_migrated`` — the generic
        # canonical-resolution test cannot cover them, and excluding them there is what
        # ``_LADDER_READERS`` records.
        "state.db": lambda: importlib.import_module("hermes_state").default_db_path_for(
            get_hermes_home()
        ),
        ".env": lambda: importlib.import_module("hermes_constants").get_env_path(),
        "auth.json": lambda: importlib.import_module("hermes_cli.auth")._auth_file_path(),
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

# ``spawn-ledger.json`` was a member of the coverage set above while it was a PROFILE ``runtime/``
# row. It is not any more: it is declared on the DATA side at ``state/spawn-ledger.json``
# (``hermes_home_layout.DATA_ROOT_ENTRIES``), because every reader of it -- the updater's
# orphan-proof rung and the Electron attach ladder, whose resolver normalises a profile home UP to
# the root holding it -- resolves the DATA root, and neither can enumerate ``profiles/``. Its
# relocation and its reader are asserted in
# ``test_logs_backups_and_data_root_relocation.py`` (``_DATA_READERS`` / ``_DATA_RELOCATED``);
# ``test_the_spawn_ledger_resolves_to_the_data_root_state_path`` below is this file's half, the
# resolver itself, because the placement is what every other test in the ledger's own file stubs
# out.

_READERS = _reader_set()
# The three ladder readers above: new->legacy ladders that resolve the legacy root spelling
# on a fresh home BY DESIGN, so the generic fresh-home canonical-resolution test excludes
# them (each gets its migrated-home equivalent below instead).
_LADDER_READERS = frozenset({"state.db", ".env", "auth.json"})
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


@pytest.mark.parametrize("name", sorted(set(_READERS) - _LADDER_READERS))
def test_a_repointed_reader_resolves_the_contract_path(home, name):
    """The reader's own resolution IS the expectation — read back through the same helper the
    reader uses, so a reader that bypassed the helper cannot pass.

    The ladder readers are excluded: on this bare fixture home they resolve the legacy root
    spelling by design (a fresh home keeps writing the root copy until the migration moves
    it), so asserting the canonical path here would fail on correct behaviour. Their
    migrated-home equivalent is ``test_a_ladder_reader_..._once_migrated`` below.
    """
    path = _READERS[name]()
    assert path == home / _declared(name)
    assert get_hermes_home_path(name, category=_category_of(name)) == path


def test_a_ladder_reader_resolves_the_canonical_path_once_migrated(home):
    """The canonical half of the ladder contract, for the three names the test above excludes.

    Seed ``state/<name>`` and both answers must name it: the production ladder and the
    contract resolver. Together with the generic legacy-served test (a root copy still wins
    while populated) this proves the ladder reads new-first and falls back, which is the
    whole relocation safety argument for these three.
    """
    for name in sorted(_LADDER_READERS):
        target = home / _declared(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Non-empty: the ``.env`` ladder only honours a POPULATED new spelling (an empty one
        # is the crashed-``profile create`` shell, which must fall through exactly like an
        # empty root copy does).
        target.write_text('{"migrated": "yes"}', encoding="utf-8")
    for name in sorted(_LADDER_READERS):
        assert _READERS[name]() == home / _declared(name)
        assert get_hermes_home_path(name, category=_category_of(name)) == home / _declared(name)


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
        if entry.category is None and entry.base in layout.root_entries(layout.PROFILE)
    )


def test_the_adjacent_rows_are_declared_and_follow_a_relocated_base():
    """Guards the guard: the ADJACENT mechanism only means anything if the sidecar rows are
    actually in the derived table with a ``None`` category. ``state.db`` and ``auth.json``
    RELOCATE to ``state/``, which is the whole reason their companions travel with the base
    instead of staying at the root — an ADJACENT row whose base moves while its companions
    stay behind would be a rule protecting a file that is not there."""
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
    """The real assertion, on a real filesystem: the sidecars end up beside the database at
    its NEW home, and the pass says in its own report that it moved them there.

    Both halves matter. The file check is the behaviour — SQLite resolves ``-wal``/``-shm``
    against the EXACT database path, so the companions of a relocating base have to land in
    the base's new directory, or the database moves out from under them. The report check is
    what makes the move auditable rather than an absence, and it is what a future change
    that widened the derived filter would break loudly instead of quietly.
    """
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


def test_auth_lock_is_adjacent_to_its_relocated_store(home):
    """``auth.lock`` is ``auth_path.with_suffix(".lock")``, so its base is ``auth.json`` — which
    now RELOCATES to ``state/`` (every reader resolves the ``_AUTH_STORE_CANDIDATES`` ladder).
    Every argument the ``state.db`` sidecars get applies to it: the lock must end up beside
    the store wherever the store resolves.

    Asserted in both directions: the contract does not place it on its own, a pass for a
    category that is not its base's leaves it alone, and the base's own pass carries it along.
    """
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


# ---------------------------------------------------------------------------
# .hermes-update-in-progress: a cross-language constant pinned at the DATA root
# ---------------------------------------------------------------------------

_UPDATE_MARKER = ".hermes-update-in-progress"


def test_the_update_marker_is_pinned_at_the_DATA_root_and_the_migration_refuses_it(home):
    """The one entry in this pass that had to be UN-relocated, for a reason no table row can carry.

    The marker is the single concurrency guard for every update entrypoint, and nine non-Python
    owners read it at a home root and never consult this contract: the Electron desktop
    (``update-marker.ts``, ``remote-lifecycle.ts``, ``managed-ssh-update.ts``,
    ``windows-remote-lifecycle.ts``), the Tauri updater (``paths.rs::update_in_progress_marker``
    plus twelve sites in ``update.rs``), and ``scripts/desktop-update/{posix.sh,windows.ps1}``.

    It is pinned on the DATA side (``DATA_ROOT_IDENTITY_FILES``), and that is the correction
    rather than a fresh decision: it used to be pinned on the PROFILE side, on the argument that
    those owners read "the home root" — but every one of them resolves the root it reads to be the
    DATA root (``$HERMES_HOME`` verbatim in the Rust updater and both shims;
    ``resolveDesktopHermesHome`` normalises a ``profiles/<name>`` spelling back up). Pinning it to a
    profile root therefore did not protect the cross-language contract, it broke it: the two Python
    sites were the only owners reading a profile root, so ``hermes update`` and the desktop updater
    each held "the" lock in a different file.

    Asserted in the same directions as the ``auth.lock`` case above, so a future relocation
    proposal fails here on the contract rather than in a race nobody would reproduce: the names
    are pinned on the DATA side (and not placed on either side), no relocation list can name them,
    and the Python reader still resolves to the data root.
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

    # ``home`` IS the data root under this fixture (``HERMES_HOME=<root>`` verbatim), which is the
    # placement the assertion above is about: the reader must land here, not under a profile home.
    assert importlib.import_module("hermes_cli.update_lock").update_marker_path() == home / _UPDATE_MARKER

    # And on the filesystem: a marker sitting at the root is left exactly there.
    (home / _UPDATE_MARKER).write_text("4242\n0\n", encoding="utf-8")
    report = migrate_category_root(home, category=STATE)
    assert (home / _UPDATE_MARKER).is_file(), "the update lock was relocated out from under nine owners"
    assert str(home / _UPDATE_MARKER) not in set(report.moved) | set(report.merged) | set(report.identical)


def test_the_spawn_ledger_resolves_to_the_data_root_state_path(home):
    """This file's half of the ledger's move off the PROFILE ``runtime/`` table.

    Every test in ``test_process_identity.py`` stubs ``_ledger_path``, and the two relocation
    files each assert the contract from their own side, so the resolver itself is asserted here —
    against a home that is the DATA root under this fixture — plus the fact that it is not under
    any profile. Without the second half the first passes by accident on a home where the profile
    home and the data root are the same directory, which is exactly what ``home`` is.
    """
    from hermes_cli import process_identity

    profile = home / "profiles" / "research"
    profile.mkdir(parents=True, exist_ok=True)

    resolved = process_identity._ledger_path()
    assert resolved == home / STATE / "spawn-ledger.json"
    assert not resolved.is_relative_to(profile)
    assert layout.classify(layout.PROFILE, "spawn-ledger.json") is None
    assert layout.classify(layout.DATA, "spawn-ledger.json") == (STATE, f"{STATE}/spawn-ledger.json")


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
    """The one rule whose breakage is unrecoverable. ``config.yaml`` and the rest are what
    identity detection reads to answer "is this a Hermes home" and "is this a live profile".
    A migration that swept one up would make the profile stop being listed, served and
    resolvable with ``-p`` — silently, on the first start after the update, with no error
    anywhere. So the guard is a raise, not a filtered row.

    ``state.db`` used to be the probe here; it now RELOCATES to ``state/`` (its readers all
    grew new->legacy ladders first), so the probe is ``config.yaml``, which is still pinned.
    """
    pinned = layout.identity_files(layout.PROFILE)
    assert "config.yaml" in pinned
    assert "state.db" not in pinned, "state.db relocates now; it must not be the refusal probe"

    monkeypatch.setitem(layout.PROFILE_ROOT_ENTRIES, "config.yaml", f"{STATE}/config.yaml")
    with pytest.raises(ValueError, match="config.yaml"):
        category_relocations(layout.PROFILE, STATE)
    with pytest.raises(ValueError, match="config.yaml"):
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


# ---------------------------------------------------------------------------
# pending-messages: the shutdown spool, where a missed legacy read is lost user messages
# ---------------------------------------------------------------------------

# The contract's home-root NAME for the shutdown spool, and the row it relocates. The category
# spells a hyphen where the entry spells an underscore, so this row RENAMES the entry into the
# category rather than moving it as-is — which is what makes the root spelling ``misplaced`` and
# what makes the write side's job "create the category, never the root name again".
_SPOOL_ENTRY = "pending_messages"


def _spool_home(home: Path) -> Path:
    """Where the contract puts the shutdown spool, read back off the table like every other
    expectation in this file."""
    resolved = layout.classify(layout.PROFILE, _SPOOL_ENTRY)
    assert resolved is not None, f"{_SPOOL_ENTRY!r} is no longer a placed home-root entry"
    return home / resolved[1]


def _pending_payload(text: str, session_id: str = "20260930_120000_spool") -> dict:
    """A payload shaped the way ``flush_pending_to_file`` writes one, carrying the ``session_id``
    a real flush payload lacks so recovery needs no key resolver to route the append."""
    return {
        "session_key": f"agent:main:cli:{session_id}",
        "reason": "shutdown",
        "ts": 1759243200,
        "data": {"text": text, "session_id": session_id},
    }


class _RecordingDB:
    """The single method ``_recover_one_payload`` needs. What is under test is which files the
    recovery pass reaches, not what ``SessionDB`` does with a message."""

    def __init__(self):
        self.appended: list[tuple[str, str, str]] = []

    def append_message(self, *, session_id, role, content, timestamp=None):
        self.appended.append((session_id, role, content))


def test_a_flush_payload_lands_under_the_pending_messages_category(home):
    """The write side follows the contract, and the LAZY category is still created by this module
    alone: a resolved path that already existed would mean the resolver had started materialising
    it, and the ``mkdir`` belongs to the flush dir exactly as it did before the relocation."""
    flush = importlib.import_module("gateway.shutdown_flush")
    canonical = _spool_home(home)
    assert "pending-messages" in layout.lazy_categories(layout.PROFILE)
    assert canonical.name != _SPOOL_ENTRY, "the contract no longer relocates this entry"
    assert not canonical.exists(), "resolving the spool must not create its category"

    assert flush.flush_pending_to_file({"agent:main:cli:x": "the only surviving copy"}) == 1

    assert [path.name for path in canonical.glob("*.json")], "the payload missed the category"
    assert not (home / _SPOOL_ENTRY).exists(), "a write recreated the root spelling"


def test_a_payload_left_at_the_legacy_root_spelling_is_still_recovered(home):
    """The data-loss guard, and the reason this is not a plain rename.

    Under FTS5 corruption this payload is a user's only surviving copy, so the read side consults
    the pre-relocation directory as well as the canonical one. Deliberately seeded with the
    canonical directory EMPTY, because that is the state where trusting the resolver's single
    answer happens to work: the write side is what has to refuse that answer.
    """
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
    """The case the resolver alone cannot serve, and the reason the recovery side reads BOTH
    directories instead of one: with the canonical spool non-empty the resolver names only the
    canonical directory, so a payload at the root beside it is the one that would be missed
    forever. Each is replayed once, and a second pass finds nothing — including at the root
    spelling, which no longer being reported ``misplaced`` depends on it being drained away.
    """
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
