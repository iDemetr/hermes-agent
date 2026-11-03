"""The last two relocations: a profile home's ``logs/`` and ``backups/``, and the DATA root.

The three passes before this one (``cache``, ``state``/``runtime``) are proved in
``test_cache_relocation.py`` and ``test_state_runtime_relocation.py``, and this file is the
same argument about the entries that were left, with the two hazards those entries carry
and the earlier ones did not:

* a profile home's ``logs/`` and ``backups/``. Both categories hold files with WRITERS whose
  destinations the contract declared before any code followed it, so a relocation that only
  moved old data would leave the writers putting new copies back where the pass just took
  them from, once per run, forever. The config backup is the interesting one: ``config.yaml``
  is pinned to the home root, and the obvious reason to keep its ``.bak-<stamp>`` receipts
  beside it is that they are pinned too. That reason does not hold, and the test says why in
  the place a reader will find it (``test_the_config_backup_restore_reads_the_writers_own_path``).
* the DATA root, where the base of a relocation can have ADJACENT companions that are
  declared never-relocatable. ``kanban.db`` is the case: ``kanban_db_connect`` derives
  ``kanban.db.init.lock`` and ``kanban.db.dispatch.lock`` from the DATABASE path, both are
  advisory locks whose byte means nothing once the holder is gone, and a base that moved
  without them would leave the init and dispatch guards flocking a file beside a database
  nobody opens while each holder still reports that it holds the lock. So the data pass moves
  a base and its companions as a UNIT, and puts the unit back when the base cannot move
  (``test_the_unit_is_left_whole_when_the_base_cannot_move``).
* the DATA root's APP_DATA/USER_DATA split. The two build receipts are the one pair here whose
  move crosses ROOTS rather than categories, and the only reader of either
  (``hermes_cli.gui_uninstall``) had to be repointed to a tree this file's other resolvers never
  touch. They are machine payload now, so they have no data-root contract row at all and the
  expectation comes from ``MACHINE_PAYLOAD`` instead of ``classify`` — stated here because this
  file's rule is otherwise that every expectation comes from ``classify``.

Every expectation is built from ``hermes_home_layout`` through ``classify`` /
``classify_derived``, never from a literal. A test that spelled the expected path out would
keep passing after the contract changed the destination, which is precisely the drift this
file exists to catch.
"""

from __future__ import annotations

import importlib
import json
import sqlite3
import sys
import time
from pathlib import Path, PurePosixPath

import pytest

import hermes_home_layout as layout
from hermes_cli.layout_migration import (
    INSTALL_ROOT_OWNED_ENTRIES,
    MACHINE_PAYLOAD,
    RELOCATED_DATA_ROOT_CATEGORIES,
    RELOCATED_PROFILE_CATEGORIES,
    _category_destination,
    adjacent_companions,
    adjacent_derived_names,
    category_relocations,
    derived_relocations,
    migrate_category_root,
    migrate_data_root,
    migrate_machine_root,
    migrate_profile_home,
)
from hermes_home_layout_check import check_home
from hermes_constants import get_data_root_path, get_hermes_home_path

LOGS = "logs"
BACKUPS = "backups"
PLATFORMS = "platforms"
LOCK = ".backup.lock"
_LEDGER = "spawn-ledger.json"
MOVED_PROFILE_CATEGORIES = (LOGS, BACKUPS)

# The categories whose READERS this file pins. Wider than MOVED_PROFILE_CATEGORIES, which is what
# this file's own migration tests MOVE: ``platforms`` is walked by the profile pass and its ten
# credential stores are served by readers in three plugins and a skill's scripts, so their coverage
# belongs here while the proof that the pass moves them belongs to ``test_layout_migration.py``.
# Kept as a separate tuple rather than folded into MOVED_PROFILE_CATEGORIES because merging them
# would make every migration assertion in this file cover a category it never seeded -- and a
# coverage test that has quietly grown a subject is how a file stops being readable.
_PROFILE_READER_CATEGORIES = (*MOVED_PROFILE_CATEGORIES, PLATFORMS)

# The part the contract's ``*`` stands for in a derived pattern: a timestamp, a pid, a
# maintenance kind. Written once so a representative name reads as the shape a real writer
# produces rather than as a second hand-written list of names.
_VARYING = "20260101-000000-42"


def _declared(side: str, name: str, categories: tuple[str, ...]) -> str:
    """The category-relative home the contract gives *name*, for either contract shape."""
    resolved = layout.classify(side, name)
    if resolved is not None and resolved[0] in categories and resolved[1] != name:
        return resolved[1]
    derived = layout.classify_derived(side, name)
    assert derived is not None and derived[0] in categories, (
        f"{name!r} is not a {categories!r} entry on the {side} side; the expectation below "
        f"would be vacuous"
    )
    return f"{derived[0]}/{name}"


def _relocated(side: str, categories: tuple[str, ...]) -> set[str]:
    """Every name the contract relocates into *categories*, literal rows AND derived patterns.

    A derived row cannot be enumerated by name (it is a pattern, not a path), so it
    contributes one representative that matches it — built from the row's own base, prefix
    and suffix, so the row's declaration is what puts the name in the set.
    """
    names = {entry.relpath for category in categories for entry in category_relocations(side, category)}
    for row in layout.derived_entries(side):
        if row.category in categories:
            names.add(f"{row.base}{row.prefix}{_VARYING}{row.suffix}")
    return names


# ---------------------------------------------------------------------------
# The readers, each paired with the production callable that resolves it
# ---------------------------------------------------------------------------

# Every reader this change repointed on the PROFILE side. The pair IS the contract: a reader
# that starts spelling its own path again fails the parametrised body below, because the real
# function and the table would disagree — which is the only reliable way to catch a missed
# reader, since a missed reader is a file that keeps looking in the old place and produces no
# error anywhere.
#
# Some of these are asserted through something other than a pure resolver, and say so at
# their rows: a WRITER is the only proof that a destination is followed, because a reader
# that only ever reads can be served by the legacy fallback forever.
_PROFILE_READERS = {
    # A writer, exercised for its effect: the storm ledger is a write-only ring buffer, and
    # ``record_start_and_check_storm`` returns a verdict rather than a path, so the file it
    # left is the assertion.
    "gateway-starts.log": lambda home: _record_gateway_start(home),
    # Both interrupt writers are ``open(..., "a")`` calls inside CLI input-loop methods that
    # cannot be invoked in isolation, so this is the resolver they call — the same exception
    # ``test_state_runtime_relocation.py`` documents for ``spawn-trees``. The
    # ``test_no_logs_entry_is_left_at_the_root`` covers what it can for them: after the pass,
    # no declared ``logs`` entry is left at the root for a writer to append to.
    "interrupt_debug.log": lambda home: get_hermes_home_path("interrupt_debug.log", category=LOGS, home=home),
    # The quarantine writer. Driven through the real function rather than through its
    # destination helper, because the sidecar renames that follow are part of the same unit
    # and only the function performs them.
    f"state.db{_VARYING}.bak": lambda home: _quarantine(home),
    # The config-migration writer: the name it invents is stamped, so the callable makes one.
    f"config.yaml.bak-{_VARYING}": lambda home: _config_backup(home),
    # The gateway's own diagnostics, declared by a commit that repointed every reader to
    # resolve by NAME. Three of the five resolve the name inside a function that then does
    # something the test cannot invoke (a component handler that installs root handlers, a
    # macOS launchd plist builder, a detached-spawn helper), so the seam is the resolver
    # those functions call rather than the function.
    "gateway.log": lambda home: get_hermes_home_path("gateway.log", category=LOGS, home=home),
    "gateway.error.log": lambda home: get_hermes_home_path("gateway.error.log", category=LOGS, home=home),
    # The OTHER writer of this name, and the one a reader cannot substitute for: the CLI's
    # ``_make_exit_diag`` closure is installed inside ``run_gateway``, so the ledger's own
    # appender is the reachable half.
    "gateway-exit-diag.log": lambda home: _append_exit_diag(home),
    # The shutdown-watchdog dump, which does have a plain resolver of its own.
    "gateway-shutdown-watchdog.log": lambda home: importlib.import_module(
        "gateway.shutdown_watchdog"
    ).get_shutdown_watchdog_dump_path(home),
    # ``gateway_faulthandler.log`` is resolved inside a runner method that OPENS the file and
    # lets a configured ``log_dir`` override the destination, so the contract answer is the
    # non-overridden branch and is the resolver that branch calls.
    "gateway_faulthandler.log": lambda home: get_hermes_home_path(
        "gateway_faulthandler.log", category=LOGS, home=home
    ),
    # The windowless sidecar. Its two writers are the Windows detach helper and the generated
    # respawn-watcher script, both of which resolve it inline before opening it.
    "gateway-stdio.log": lambda home: get_hermes_home_path("gateway-stdio.log", category=LOGS, home=home),
    # The quick-snapshot tree. Its row points at the ``backups`` CATEGORY root rather than at
    # ``backups/state-snapshots``, so the reader that answers "where do snapshots live" returns
    # that category root — the merge, not a second spelling.
    "state-snapshots": lambda home: importlib.import_module(
        "hermes_cli.backup"
    )._quick_snapshot_root(home),
    # The /rollback shadow store. Its accessor is a real production callable rather than the
    # bare resolver: ``tools.checkpoint_manager._resolve_checkpoint_base`` exists precisely
    # because the import-time ``CHECKPOINT_BASE`` freezes to the LAUNCH profile under the
    # multiplexed gateway, so the resolver is the seam that makes the answer per-call. Asserting
    # the resolver itself would be the vacuous half of the pair; this asserts the thing that
    # reads it.
    "checkpoints": lambda home: importlib.import_module(
        "tools.checkpoint_manager"
    )._resolve_checkpoint_base(),
    # The ten ``platforms`` stores, whose category the PROFILE pass walks. A row with nothing
    # behind it is a file that keeps looking in the old place and produces no error anywhere, so
    # each is asserted through the callable that resolves it rather than through the resolver --
    # except where no callable answers with a path, which is what the comment on each of those
    # rows says, and why four of the ten drive a WRITER and read it back.
    #
    # The Slack store and the A2A audit log are read through their own loaders, the Chat bot id
    # and the Feishu dedup roster round-trip a write through a real adapter, and the thread-count
    # store writes through ``_ThreadCountStore.incr``. The remaining five are plain callables.
    "slack_tokens.json": lambda home: _slack_saved_tokens(home),
    "google_token.json": lambda home: _gws_token_path(),
    "google_chat_bot_id.json": lambda home: _google_chat_bot_id_cache(home),
    "google_chat_thread_counts.json": lambda home: _google_chat_thread_counts(home),
    "google_chat_user_tokens": lambda home: importlib.import_module(
        "plugins.platforms.google_chat.oauth"
    )._user_tokens_dir(),
    "google_chat_user_oauth_pending": lambda home: importlib.import_module(
        "plugins.platforms.google_chat.oauth"
    )._pending_auth_dir(),
    "feishu_comment_rules.json": lambda home: importlib.import_module(
        "plugins.platforms.feishu.feishu_comment_rules"
    )._rules_file(),
    "feishu_comment_pairing.json": lambda home: importlib.import_module(
        "plugins.platforms.feishu.feishu_comment_rules"
    )._pairing_file(),
    "feishu_seen_message_ids.json": lambda home: _feishu_dedup_state(home),
    "a2a_audit.jsonl": lambda home: _a2a_audit_record(home),
}

# Profile-side rows this pass relocates that have NO reader callable, so none could be repointed
# and the coverage assertion needs a name for it. EMPTY, and deliberately not a subtraction: every
# one of the ten ``platforms`` stores is reachable from Python, four of them through a writer whose
# file is the only honest assertion, and each of those is in the table above with its reason. It is
# spelled out as its own set rather than left implicit so the next genuinely readerless row is
# DECLARED here, with a reason, and the coverage assertion keeps being an equality. A set that can
# quietly absorb a leftover would stop catching anything, which is the failure this table exists to
# prevent -- the reader that keeps looking in the old place and says nothing.
_PROFILE_READERLESS: frozenset[str] = frozenset()

# Every reader this change repointed on the DATA side.
_DATA_READERS = {
    "kanban.db": lambda root: importlib.import_module("hermes_cli.kanban_db").kanban_db_path(),
    "shared-state.db": lambda root: importlib.import_module("gateway.hosted_rooms").default_db_path(),
    "bot_relay": lambda root: importlib.import_module("tools.bot_relay").relay_root(root),
    LOCK: lambda root: _data_backup_lock(root),
    # The ledger's own resolver, called with the data root passed explicitly. Production resolves
    # ``get_default_hermes_root()`` and joins ``state/`` by hand rather than going through
    # ``get_data_root_path``, which would hand back the root spelling while a stray copy is still
    # there — so this entry asserts the destination WITHOUT claiming the ladder, and the two tests
    # below pin the difference between the two spellings.
    "spawn-ledger.json": lambda root: importlib.import_module(
        "hermes_cli.process_identity"
    )._ledger_path(),
    # The update memo. Production resolves it with no ``root`` argument (the memo belongs to the
    # install, so the data root is the only base it has); the fixture's ``data_root`` IS that root,
    # so the two agree and this entry asserts the destination.
    "source-checks": lambda root: get_data_root_path("source-checks", category="cache"),
}

# Contract rows this pass relocates that have NO reader in Python, so none was repointed and
# the two-directional coverage assertions need a name. Kept as an explicit, individually
# justified set rather than a subtraction: a set that can absorb any leftover would stop
# catching anything.
#
# ``tui-theme-boot.json`` has a writer and a reader, and both are OUTSIDE Python:
# ``ui-tui/src/lib/themeBoot.ts`` resolves the name against ``HERMES_HOME`` and was repointed
# with them (``cache/`` -> ``state/``). There is no Python callable to call, which is why it is
# listed here rather than left to be noticed. ``test_the_readerless_boot_hint_is_declared_where_
# the_tui_writer_mkdirs_its_directory`` asserts the half of that pair this file can see.
#
# ``web-ui-build-stamp.json`` is NOT in this set because it is no longer a data-root row at
# all: a build receipt belongs to the installation, so it moved to ``MACHINE_PAYLOAD`` and off
# the contract entirely — see ``test_the_build_receipts_are_machine_payload_not_data_root_rows``.
_DATA_READERLESS = frozenset({"tui-theme-boot.json"})

# The two build receipts, by NAME only. Their destination is not written here: it is whatever
# ``MACHINE_PAYLOAD`` declares, which is the whole point of the move — see ``_machine_relpath``.
_BUILD_STAMPS = ("desktop-build-stamp.json", "web-ui-build-stamp.json")


def _machine_relpath(name: str) -> str:
    """The install-root-relative home ``MACHINE_PAYLOAD`` declares for the receipt called *name*.

    Read off the table rather than written out, for the same reason every other expectation in
    this file comes from ``classify``: the receipt's placement is a machine-side declaration, and
    a literal here would keep passing after that table changed where the receipt goes.
    """
    relpaths = [entry.relpath for entry in MACHINE_PAYLOAD if PurePosixPath(entry.relpath).name == name]
    assert len(relpaths) == 1, f"{name!r} is not a single MACHINE_PAYLOAD entry: {relpaths}"
    return relpaths[0]


def _record_gateway_start(home: Path) -> Path:
    """Write one storm-ledger entry through the gateway's own writer; return the file.

    ``record_start_and_check_storm`` answers with a verdict rather than a path, so what is on
    disk is the only thing that shows where the writer put it. Both halves matter: the declared
    file existing proves the writer followed the contract, and the root copy being absent
    proves it did not merely read a legacy one.
    """
    importlib.import_module("gateway.status").record_start_and_check_storm()
    declared = home / _declared(layout.PROFILE, "gateway-starts.log", MOVED_PROFILE_CATEGORIES)
    assert declared.is_file(), f"the storm ledger was not written where the contract says ({declared})"
    assert not (home / "gateway-starts.log").exists(), "the ledger was still written at the home root"
    return declared


def _append_exit_diag(home: Path) -> Path:
    """Append one unclean-exit record through the lifecycle ledger's own writer; return the file.

    The ledger is one of this name's TWO writers on purpose (see ``_make_exit_diag`` at its
    row), and it is the one that can be called directly: the CLI's recorder is a closure
    installed inside ``run_gateway``. Same two halves as ``_record_gateway_start`` — the
    declared file existing proves the writer followed the contract, the root copy's absence
    proves it did not merely append to a legacy one.
    """
    importlib.import_module("gateway.lifecycle_ledger")._append_exit_diag(
        {"tag": "relocation-probe"}, home
    )
    declared = home / _declared(layout.PROFILE, "gateway-exit-diag.log", MOVED_PROFILE_CATEGORIES)
    assert declared.is_file(), f"the exit diagnostic was not written where the contract says ({declared})"
    assert not (home / "gateway-exit-diag.log").exists(), "the diagnostic was still written at the home root"
    return declared


def _quarantine(home: Path) -> Path:
    """Quarantine a zero-byte ``state.db`` for real; return where the copy went.

    Compared by DIRECTORY, not by full path: the writer mints the ``<kind>-<timestamp>-<pid>``
    segment itself, so the only thing a test can pin is the category the contract placed it in.
    """
    db = home / "state.db"
    db.write_bytes(b"")
    (home / "state.db-wal").write_bytes(b"")
    quarantined = importlib.import_module("hermes_state_dbfile").quarantine_invalid_state_db(db)
    assert quarantined is not None, "the quarantine was refused; the test proves nothing"
    return quarantined


def _config_backup(home: Path) -> Path:
    """Run the pre-migration config writer's path chooser; return the copy's destination."""
    from hermes_cli.post_update import _backup_path

    return _backup_path(home / "config.yaml", _VARYING)


def _artifact(paths: list, name: str) -> Path:
    """The entry of a removal list whose NAME is *name*, whatever position it holds."""
    for path in paths:
        if path.name == name:
            return path
    raise AssertionError(f"{name} is not in {paths}")


def _data_backup_lock(root: Path) -> Path:
    """Take the data root's backup slot for real; return the lock file the contract names."""
    with importlib.import_module("hermes_cli.backup")._backup_operation_lock(root, side="data"):
        pass
    expected = root / _declared(layout.DATA, LOCK, RELOCATED_DATA_ROOT_CATEGORIES)
    assert expected.is_file(), f"the backup slot was not taken at {expected}"
    return expected


# The google-workspace skill ships its scripts OUTSIDE every package, so its directory goes on
# ``sys.path`` the way each script's own ``__main__`` puts it there. Nothing in this tree imports a
# name it shadows, and the module imports ``hermes_constants`` for real when it is available -- which
# is the half of the contract that matters, since the fallback cannot know it.
_GOOGLE_WORKSPACE_SCRIPTS = (
    Path(__file__).resolve().parents[2] / "skills" / "productivity" / "google-workspace" / "scripts"
)


def _gws_token_path() -> Path:
    """The google-workspace skill's own resolver for ``google_token.json``, called for real.

    Three sites resolve this name: ``gws_bridge.get_token_path`` and the module constants
    ``google_api.TOKEN_PATH`` and ``setup.TOKEN_PATH``. The function is the one asserted, and the
    reason is the same one ``tools.checkpoint_manager``'s row gives: a constant is frozen to
    whichever profile was active when the module was imported, so a constant assertion would pass
    against a home the script never writes to, and would keep passing under a multiplexed gateway
    that serves five.
    """
    if str(_GOOGLE_WORKSPACE_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_GOOGLE_WORKSPACE_SCRIPTS))
    return importlib.import_module("gws_bridge").get_token_path()


def _slack_saved_tokens(home: Path) -> Path:
    """Load a saved Slack bot token through the adapter's own loader; return where it came from.

    ``_load_slack_bot_tokens`` answers with a LIST of tokens rather than a path, so the store
    itself is the only thing that can be the assertion -- and it has to be: a loader still reading
    the root spelling returns the same list from an empty home. So the file is written where the
    contract says, and the token is found only if the loader went there for it.
    """
    declared = home / _declared(layout.PROFILE, "slack_tokens.json", _PROFILE_READER_CATEGORIES)
    declared.parent.mkdir(parents=True, exist_ok=True)
    declared.write_text('{"T0001": {"token": "xoxb-saved", "team_name": "Saved"}}', encoding="utf-8")

    tokens = importlib.import_module("plugins.platforms.slack.adapter")._load_slack_bot_tokens(
        "", quiet=True
    )

    assert "xoxb-saved" in tokens, f"the saved token was not read from {declared}: {tokens}"
    return declared


def _google_chat_adapter():
    """A real ``GoogleChatAdapter``, because both of its stores are attributes ``__init__`` sets.

    Building the adapter is the only way to see the paths IT resolved. Asserting the resolver these
    two lines call would be the vacuous half of the pair: the resolver is the thing under test, and
    nothing would notice if the adapter kept joining the root spelling beside it.
    """
    from gateway.config import PlatformConfig

    return importlib.import_module(
        "plugins.platforms.google_chat.adapter"
    ).GoogleChatAdapter(PlatformConfig())


def _google_chat_bot_id_cache(home: Path) -> Path:
    """Round-trip the Chat bot-identity cache through the adapter's own writer and reader.

    ``_bot_id_cache_path`` is a METHOD, not a module constant, because the multiplexed gateway must
    not freeze the cache to the launch profile -- so the pair is the real one. The writer is what
    makes it a reader proof: ``platforms`` is a lazy category the migration never scaffolds, so the
    writer mkdirs the file's own parent and the reader finds the file only if both resolved the same
    spelling.
    """
    adapter = _google_chat_adapter()
    declared = home / _declared(layout.PROFILE, "google_chat_bot_id.json", _PROFILE_READER_CATEGORIES)

    adapter._save_cached_bot_id("users/1234")

    assert declared.is_file(), f"the bot id cache was not written at {declared}"
    assert adapter._load_cached_bot_id() == "users/1234", (
        "the bot id this adapter wrote is not the one it reads back"
    )
    return adapter._bot_id_cache_path()


def _google_chat_thread_counts(home: Path) -> Path:
    """Increment a thread counter through the store ``__init__`` built, and read the file back.

    A WRITER assertion for a name whose reader is a private attribute: ``_thread_count_store`` is
    constructed from the resolver's answer and nothing outside the adapter can reach the path, so
    the store's own increment -- which writes through, and mkdirs the lazy ``platforms`` parent --
    is what shows where this adapter persists. The store's ``_path`` is returned because that is
    the only answer the adapter holds; the writer is what makes believing it worthwhile.
    """
    adapter = _google_chat_adapter()
    declared = home / _declared(
        layout.PROFILE, "google_chat_thread_counts.json", _PROFILE_READER_CATEGORIES
    )

    assert adapter._thread_count_store.incr("spaces/AAA", "general") == 0

    assert declared.is_file(), f"the thread-count store was not written at {declared}"
    assert json.loads(declared.read_text(encoding="utf-8")) == {"spaces/AAA": {"general": 1}}
    return adapter._thread_count_store._path


def _feishu_dedup_state(home: Path) -> Path:
    """Persist the inbound dedup roster through the adapter, then reload it through a second one.

    ``self._dedup_state_path`` is assigned in ``__init__`` from the contract resolver, so two
    instances are the point rather than the cost: the claim is that the WRITER's path and the
    READER's path are one file. A roster persisted to one spelling and reloaded from the other is a
    gateway that forgets every message it has already handled, and it fails silently -- the symptom
    is duplicate replies, not an error.
    """
    module = importlib.import_module("plugins.platforms.feishu.adapter")
    declared = home / _declared(
        layout.PROFILE, "feishu_seen_message_ids.json", _PROFILE_READER_CATEGORIES
    )
    from gateway.config import PlatformConfig

    writer = module.FeishuAdapter(PlatformConfig())
    writer._seen_message_ids["om_test_message_id"] = time.time()
    writer._seen_message_order.append("om_test_message_id")

    writer._persist_seen_message_ids()

    assert declared.is_file(), f"the dedup roster was not written at {declared}"
    reader = module.FeishuAdapter(PlatformConfig())
    reader._load_seen_message_ids()
    assert "om_test_message_id" in reader._seen_message_ids, (
        "the roster this adapter persisted is not the one it reloads"
    )
    return declared


def _a2a_audit_record(home: Path) -> Path:
    """Append one A2A audit record through the plugin's own writer; return the file.

    ``audit`` never raises -- it swallows everything, logging at debug -- which is exactly why it
    cannot be asserted by what it returns. The file is the assertion, and the absence of the root
    spelling is the second half: a writer that fell back to it would leave a record in a place no
    reader opens, which is an audit trail nobody can rely on.
    """
    importlib.import_module("plugins.platforms.a2a.security").audit(
        "inbound", "peer.example", "task-1", "a summary"
    )
    declared = home / _declared(layout.PROFILE, "a2a_audit.jsonl", _PROFILE_READER_CATEGORIES)
    assert declared.is_file(), f"the audit record was not written where the contract says ({declared})"
    assert not (home / "a2a_audit.jsonl").exists(), "the audit record was still written at the home root"
    return declared


# ---------------------------------------------------------------------------
# Fixtures: one profile home, and one data root that holds it
# ---------------------------------------------------------------------------


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A profile home the process actually resolves, with an identity marker on it."""
    root = tmp_path / "data" / "profiles" / "default"
    root.mkdir(parents=True)
    (root / "config.yaml").write_text("telemetry: {}\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(root))
    return root


@pytest.fixture
def data_root(home):
    """The data root that holds *home*, which is what the data-side resolvers must see."""
    return home.parent.parent


@pytest.fixture
def install_root(tmp_path, monkeypatch):
    """A genuine SPLIT install: ``HERMES_INSTALL_DIR`` naming a tree beside the data root.

    Not optional. ``get_install_root_dir()`` returns the data root when no install location is
    declared, which is every single-tree install, so a test that omitted this fixture would pass
    against a data-root spelling and prove nothing about the anchor the receipts moved to.
    """
    root = tmp_path / "install"
    root.mkdir()
    monkeypatch.setenv("HERMES_INSTALL_DIR", str(root))
    return root


def _seed_sqlite(path: Path) -> None:
    """Create a real database, closing the handle before returning.

    Explicitly closed rather than left to a ``with`` block: ``sqlite3``'s context manager
    commits a TRANSACTION, it does not close the connection, and a ``Connection`` sits in a
    reference cycle, so the file can still be open when the migration tries to move it. On
    Windows that is a sharing violation and the move is reported as a conflict — the refusal
    path working, not a failure, and a confusing one to debug in a test about relocation.
    """
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE t(x)")
        connection.execute("INSERT INTO t VALUES (1)")
        connection.commit()
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# Coverage: the reader list and the relocation list are the same list, both ways
# ---------------------------------------------------------------------------

_PROFILE_RELOCATED = _relocated(layout.PROFILE, _PROFILE_READER_CATEGORIES)
_DATA_RELOCATED = _relocated(layout.DATA, RELOCATED_DATA_ROOT_CATEGORIES)


def test_every_profile_reader_covers_every_relocated_profile_entry():
    assert set(_PROFILE_READERS) | _PROFILE_READERLESS == _PROFILE_RELOCATED, (
        f"uncovered: {sorted(_PROFILE_RELOCATED - set(_PROFILE_READERS) - _PROFILE_READERLESS)}, "
        f"orphaned: {sorted(set(_PROFILE_READERS) - _PROFILE_RELOCATED)}"
    )


def test_every_data_reader_covers_every_data_root_entry():
    assert set(_DATA_READERS) | _DATA_READERLESS == _DATA_RELOCATED, (
        f"uncovered: {sorted(_DATA_RELOCATED - set(_DATA_READERS) - _DATA_READERLESS)}, "
        f"orphaned: {sorted(set(_DATA_READERS) - _DATA_RELOCATED)}"
    )


def test_install_id_is_machine_payload_while_the_spawn_ledger_is_data_root_state():
    """The two names that used to be asserted together, and are NOT the same case.

    ``install_id`` is read on the INSTALL side — ``hermes_cli.install_identity`` resolves it
    through ``get_install_root_dir()`` — and ``MACHINE_PAYLOAD`` already moves it there, so the
    data-root pass must not relocate it a second time: an install that minted a NEW identity
    rather than finding the old one is the failure this exclusion prevents.

    ``spawn-ledger.json`` is the mirror image: nothing reads it on the INSTALL side (the Electron
    resolver normalises a profile home UP to the DATA root), so carrying it in ``MACHINE_PAYLOAD``
    would leave a second writer producing a machine-root copy beside the data-root one — the
    two-spellings state ``hermes_home_layout`` documents at ``active_profile``. Its home is
    ``state/spawn-ledger.json`` on the DATA root, which the ordinary data-root category pass
    moves like every other ``state/`` entry, and no install-side row may remain.

    The negative half is the install side: an install-root copy must be an ``undeclared`` name,
    which is what makes the leftover reportable rather than something the contract blesses.
    """
    assert "install_id" in INSTALL_ROOT_OWNED_ENTRIES
    # NOT declared on the data side, and deliberately so: the machine pass owns the name and
    # carries it data->install. A data row pointing at ``state/install_id`` was a declaration with
    # no pass on either side to honour it -- the data pass drops it (INSTALL_ROOT_OWNED_ENTRIES),
    # and on a single-tree install the machine pass declines too. See the note in
    # ``hermes_home_layout.DATA_ROOT_ENTRIES``.
    assert layout.classify(layout.DATA, "install_id") is None, "no data-side row may remain"
    assert layout.classify(layout.INSTALL, "install_id") == ("install_id", "install_id")
    assert "install_id" not in _DATA_RELOCATED
    assert "install_id" not in {entry.relpath for entry in category_relocations(layout.DATA, None)}

    ledger = "spawn-ledger.json"
    assert ledger not in INSTALL_ROOT_OWNED_ENTRIES, "it is not machine payload"
    assert ledger not in {entry.relpath for entry in MACHINE_PAYLOAD}
    assert layout.classify(layout.INSTALL, ledger) is None, "no install-side row may remain"
    assert layout.classify(layout.PROFILE, ledger) is None, "the ledger is not per-profile state"
    assert layout.classify(layout.DATA, ledger) == ("state", "state/spawn-ledger.json")
    assert ledger in _DATA_RELOCATED
    assert ledger in {entry.relpath for entry in category_relocations(layout.DATA, "state")}


def test_a_ledger_at_the_data_root_is_misplaced_and_the_install_root_copy_is_undeclared(install_root, data_root):
    """Why the row placement is the honest verdict rather than a silent no-op.

    The validator judges home-ROOT entries, so the root spelling is the one position the contract
    can speak about at all — and with the row declared on the DATA side a copy at that root is
    exactly what it reports: ``misplaced``, with the data-root category pass relocating it. A
    migration that quietly left it alone would be the worse outcome: two ledgers, one writer each,
    and no report. On the INSTALL side nothing declares the name, so a copy there is
    ``undeclared`` and no relocation list may claim it.
    """
    (data_root / _LEDGER).write_text("[]", encoding="utf-8")
    report = check_home(layout.DATA, data_root)
    assert _LEDGER in {entry.name for entry in report.misplaced}, sorted(report.misplaced)
    assert _LEDGER not in report.undeclared, sorted(report.undeclared)
    assert _LEDGER in {entry.relpath for entry in category_relocations(layout.DATA, None)}

    (install_root / _LEDGER).write_text("[]", encoding="utf-8")
    report = check_home(layout.INSTALL, install_root)
    assert _LEDGER in report.undeclared, sorted(report.undeclared)
    assert report.misplaced == (), sorted(report.misplaced)
    assert _LEDGER not in {entry.relpath for entry in category_relocations(layout.INSTALL, None)}


# ---------------------------------------------------------------------------
# The build receipts: machine payload, on the install side, with no data-root row
# ---------------------------------------------------------------------------


def test_the_build_receipts_are_machine_payload_not_data_root_rows(data_root):
    """Why the two receipts are the one pair this file cannot hold to the data-root rule.

    A receipt records what a build produced, and what it produced is the installation. So there
    is no ``DATA_ROOT_ENTRIES`` row for either: the published contract describes the two HOME
    roots and says nothing about the install root, and a row would have claimed a destination
    for a file whose home is on the other side of the split. What is asserted instead is the
    positive claim — ``MACHINE_PAYLOAD`` carries both, as loose files beside the install's
    other caches — and that a copy sitting at the DATA ROOT is REPORTED rather than ignored,
    which is what makes removing the row safe: the old spelling becomes an ``undeclared``
    regression on the very next validator run instead of a silent no-op.
    """
    for name in _BUILD_STAMPS:
        assert layout.classify(layout.DATA, name) is None, "the receipt still has a data-root row"
        assert name not in {entry.relpath for entry in category_relocations(layout.DATA, None)}
        relpath = _machine_relpath(name)
        assert relpath in INSTALL_ROOT_OWNED_ENTRIES, "the install side is not excluded from the data pass"
        entry = next(e for e in MACHINE_PAYLOAD if e.relpath == relpath)
        assert entry.merge == "date", "a loose receipt merges by date, like install_id"

    # A root copy is still reported. The validator judges home-ROOT entries, so this is the one
    # position the contract can speak about at all.
    (data_root / _BUILD_STAMPS[0]).write_text("{}", encoding="utf-8")
    report = check_home(layout.DATA, data_root)
    assert _BUILD_STAMPS[0] in report.undeclared, sorted(report.undeclared)


def test_the_desktop_build_receipt_resolves_under_the_install_root(install_root, data_root):
    """The one repointed reader whose anchor changed ROOTS, which is the whole risk in it.

    ``source_built_gui_artifacts`` used to be HANDED a home and answered with paths under it, so
    a receipt that resolved back under its argument looked right on every single-tree install —
    which is the layout that has never had a bug here — while missing entirely on a re-homed one.
    It now takes no home at all and anchors on ``get_install_root_dir()``, so the assertion is by
    NAME (the callable returns a removal list, so position proves nothing), and the two anchors
    are shown to differ on this machine.

    The four sibling build paths are asserted too, and the point of doing them in the same test is
    that they moved for the SAME reason: ``apps/desktop/{dist,release,node_modules}`` and the
    workspace-root ``node_modules`` live inside the checkout, and a profile home has no
    ``hermes-agent/`` under it at all.
    """
    from hermes_cli.gui_uninstall import source_built_gui_artifacts

    install_root, data_root = Path(install_root), Path(data_root)
    assert install_root != data_root, "the fixture did not split the roots; the anchor proves nothing"

    artifacts = source_built_gui_artifacts()
    checkout = install_root / "hermes-agent"
    desktop = checkout / "apps" / "desktop"
    assert artifacts == [
        desktop / "dist", desktop / "release", desktop / "node_modules",
        checkout / "node_modules",
        install_root / _machine_relpath("desktop-build-stamp.json"),
    ]
    assert _artifact(artifacts, "desktop-build-stamp.json") == install_root / _machine_relpath(
        "desktop-build-stamp.json")
    for path in artifacts:
        assert path.is_relative_to(install_root), path
        assert not path.is_relative_to(data_root), path
    # The two data-side entries a reader CAN reach resolve under the data root instead.
    assert not artifacts[-1].is_relative_to(
        _category_destination(data_root, layout.DATA, "shared-state.db")
    )
    assert not artifacts[-1].is_relative_to(
        _category_destination(data_root, layout.DATA, "tui-theme-boot.json")
    )


def test_the_machine_migration_moves_the_build_receipts_and_is_idempotent(install_root, data_root):
    """The cross-root move, with the receipt's destination read off the declaration.

    Seeded at ``<data root>/cache/<name>``, which is where a pre-split build put it and is the
    ``relpath`` under the data-root source. The report is the assertion as much as the disk is:
    a cross-root move has to name what it moved, because the caller is a bootstrap that logs
    the report and nothing else. A second run is a no-op for the reason every pass here is —
    the drained source is the marker.
    """
    seeded = {}
    for name in _BUILD_STAMPS:
        source = data_root / _machine_relpath(name)
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(f"built by {name}", encoding="utf-8")
        seeded[name] = source

    first = migrate_machine_root(install_root, data_root)

    assert not first.conflicts, first.conflicts
    assert first.changed
    for name, source in seeded.items():
        destination = install_root / _machine_relpath(name)
        assert destination.is_file(), f"{name} did not cross onto the install root"
        assert destination.read_text(encoding="utf-8") == f"built by {name}"
        assert not source.exists(), f"{name} was copied, not moved"
        assert str(source) in first.moved, sorted(first.moved)

    second = migrate_machine_root(install_root, data_root)
    assert not second.changed
    assert not second.moved and not second.merged and not second.identical


def test_the_readerless_boot_hint_is_declared_where_the_tui_writer_mkdirs_its_directory():
    """The TUI's reader is TypeScript, so this asserts the half Python can actually see.

    ``ui-tui/src/lib/themeBoot.ts`` resolves ``tui-theme-boot.json`` against ``HERMES_HOME`` and
    mkdirs its own parent on first write, and there is no Python caller of either. Reading the
    ``.ts`` to check its spelling would test the shape of the source rather than behaviour — it
    passes on a rewire and cannot run against the bundled artifact — so the assertion is the
    contract half: the name IS placed, its category is one a data root may carry, and that
    category is scaffolded. Scaffolded is the load-bearing word for a relocated hint: the TUI
    writer's ``mkdirSync`` stays correct either way, but a home whose directory the skeleton
    already creates is one where a write cannot fail for want of a parent.
    """
    name = next(iter(_DATA_READERLESS))
    resolved = layout.classify(layout.DATA, name)

    assert resolved is not None and resolved[1] != name, "the readerless entry is not placed"
    category = resolved[0]
    assert category in layout.category_names(layout.DATA)
    assert category in {d.split("/", 1)[0] for d in layout.skeleton_dirs(layout.DATA)}
    # And it is genuinely data-root work: the destination is a relocation, so the pass moves it.
    assert _category_destination(Path("root"), layout.DATA, name) == Path("root") / resolved[1]


# ---------------------------------------------------------------------------
# Each repointed reader resolves the contract path
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(_PROFILE_READERS))
def test_a_profile_reader_resolves_the_contract_path(home, name):
    resolved = _PROFILE_READERS[name](home)
    declared = home / _declared(layout.PROFILE, name, _PROFILE_READER_CATEGORIES)
    # The quarantine writer mints its own ``<kind>-<timestamp>-<pid>`` segment, so it is
    # compared by the destination the contract chose for it; every other reader returns the
    # whole path.
    if name.endswith(".bak") and not name.startswith("config.yaml"):
        assert resolved.parent == declared.parent, f"{name} went to {resolved.parent}, not {declared.parent}"
    else:
        assert resolved == declared


@pytest.mark.parametrize("name", sorted(_DATA_READERS))
def test_a_data_reader_resolves_the_contract_path(data_root, name):
    assert _DATA_READERS[name](data_root) == data_root / _declared(
        layout.DATA, name, RELOCATED_DATA_ROOT_CATEGORIES
    )


# The pre-relocation root spelling of a relocated name IS its own name, so the fallback is
# exercised by seeding ``<root>/<name>``. The exclusions are both cases where serving the root
# copy would be the wrong answer rather than a missing feature:
#
# * the backup slot: a lock is not data to be served from a legacy copy, it is a mutual-exclusion
#   point, and asserting it separately below is more honest than pretending the two are the same.
# * the spawn ledger: its writer joins ``state/`` onto the data root rather than going through
#   ``get_data_root_path``, so a populated root copy is NOT served. A roster of live
#   ``(pid, create_time)`` pairs is what a reaper proves an orphan from and what Desktop's attach
#   ladder reads; keeping it alive in two files indefinitely lets one drift from the other, which
#   is the two-spellings failure the whole placement argument exists to prevent. The row still
#   RELOCATES the stray copy — ``test_a_ledger_at_the_data_root_is_misplaced...`` and
#   ``test_the_spawn_ledger_resolves_to_the_data_root_state_path`` both assert it — so the file is
#   reported and moved, never silently served.
_LEGACY_SERVABLE = tuple(sorted(set(_DATA_READERS) - {LOCK, _LEDGER}))


@pytest.mark.parametrize("name", _LEGACY_SERVABLE)
def test_a_populated_root_copy_is_still_served(data_root, name):
    """The upgrade case on the data side, for every entry with a reader.

    ``kanban.db`` alone is read by nineteen call sites through one resolver, so a reader that
    ignored the fallback would strand every board worker on an upgraded install until the
    first successful migration pass. A populated root copy wins.
    """
    legacy = data_root / name
    if name == "bot_relay":
        legacy.mkdir(exist_ok=True)
        (legacy / "roster.json").write_text("{}", encoding="utf-8")
    else:
        legacy.write_text("carried-over", encoding="utf-8")
    assert _DATA_READERS[name](data_root) == legacy


def test_the_backup_slot_still_locks_the_root_copy_an_unmigrated_home_has(data_root):
    """The lock is the one entry where the fallback is a feature, not a courtesy.

    A home whose relocation has not run holds ``<root>/.backup.lock``, and an old binary and
    a new one have to exclude each other through the SAME file or a full backup and a quick
    snapshot could run at once. So the root copy wins while it has content, exactly as for
    every other relocated name — and the assertion is that both spellings lead to one lock.
    """
    legacy = data_root / LOCK
    legacy.write_text(" ", encoding="utf-8")

    with importlib.import_module("hermes_cli.backup")._backup_operation_lock(data_root, side="data"):
        pass

    assert legacy.is_file(), "an un-migrated home's root lock was bypassed"
    assert not (data_root / _declared(layout.DATA, LOCK, RELOCATED_DATA_ROOT_CATEGORIES)).exists()


def test_an_empty_legacy_directory_does_not_shadow_the_contract_path(data_root):
    """The #27602 rule, restated for the data root — and its real scope, which is DIRECTORIES.

    ``_legacy_path_has_content`` counts any file as occupied whatever its size, so only a
    directory carries the emptiness rule; a bare ``bot_relay/`` is scaffolding, a hand-made
    ``mkdir``, and serving the contract path from it would hide a populated
    ``platforms/relay/`` behind a directory holding nothing.
    """
    (data_root / "bot_relay").mkdir()
    assert _DATA_READERS["bot_relay"](data_root) == data_root / _declared(
        layout.DATA, "bot_relay", RELOCATED_DATA_ROOT_CATEGORIES
    )


# ---------------------------------------------------------------------------
# The config backup: why adjacency is not load-bearing
# ---------------------------------------------------------------------------


def test_the_config_backup_restore_reads_the_writers_own_path(home):
    """The whole adjacency question, settled by the two functions that make it.

    The tempting reason to keep ``config.yaml.bak-<stamp>`` beside ``config.yaml`` is that
    ``config.yaml`` is identity-pinned, so its receipts should be pinned too. The rollback
    says otherwise, and this exercises the exact pair ``hermes update`` runs: the writer takes
    the copy where the contract places it, and the restore puts the original back from the
    mapping the writer returned. A restore that re-derived a name from the home — or a writer
    that renamed rather than copied — would fail here instead of at a user's rollback.
    """
    from hermes_cli.post_update import _backup_existing, _restore_backups

    config = home / "config.yaml"
    config.write_text("migrated: {}\n", encoding="utf-8")

    backups = _backup_existing((config,))
    copied = backups[config]
    # The writer mints its own stamp, so the destination is checked as the contract's answer
    # for the name the writer actually produced — not for a name this test picked.
    assert copied == home / _declared(layout.PROFILE, copied.name, MOVED_PROFILE_CATEGORIES)
    assert copied.is_file()
    assert copied.read_text(encoding="utf-8") == "migrated: {}\n", "the copy is the pre-image"

    config.write_text("corrupted: {}\n", encoding="utf-8")
    assert _restore_backups(backups) == [config]
    assert config.read_text(encoding="utf-8") == "migrated: {}\n", "the restore did not find the copy"


def test_a_name_the_contract_does_not_place_keeps_the_beside_the_original_spelling(home):
    """The other half of ``_backup_path``'s rule, and the reason it is a rule at all.

    The same writer also copies ``.env``, whose ``.bak-<stamp>`` the contract declares no row
    for. A resolver that guessed a category for it would put a copy of the user's secrets
    somewhere no table accounts for; one that resolved every name through the contract would
    have to raise on a backup the writer must take. So the unplaced name keeps the spelling it
    has always had, which is also the spelling the validator can see.
    """
    (home / ".env").write_text("TOKEN=1\n", encoding="utf-8")
    from hermes_cli.post_update import _backup_path

    assert _backup_path(home / ".env", _VARYING) == home / f".env.bak-{_VARYING}"
    assert layout.classify_derived(layout.PROFILE, f".env.bak-{_VARYING}") is None


# ---------------------------------------------------------------------------
# The kanban unit: base + ADJACENT companions, or neither
# ---------------------------------------------------------------------------


def _seed_kanban_unit(root: Path) -> dict[str, Path]:
    """A data root holding a default board's database and everything derived from its path."""
    _seed_sqlite(root / "kanban.db")
    members = {"kanban.db": root / "kanban.db"}
    for kind in ("init", "dispatch"):
        name = f"kanban.db.{kind}.lock"
        (root / name).write_text(" ", encoding="utf-8")
        members[name] = root / name
    return members


def test_the_adjacent_locks_are_declared_for_exactly_this_reason(data_root):
    """Guards the guard: the companions are ADJACENT, and the base is the one thing that moves.

    They are declared ADJACENT, so no relocation list can name them; the base is a
    ``kanban``-category root entry, so the data pass moves it. That combination is the whole
    hazard, and it is why the pass moves a unit rather than a file.
    """
    seeded = _seed_kanban_unit(data_root)
    for name in ("kanban.db.init.lock", "kanban.db.dispatch.lock"):
        derived = layout.classify_derived(layout.DATA, name)
        assert derived == (None, "kanban.db"), f"{name} is not ADJACENT to the board database"
        assert layout.classify(layout.DATA, name) is None
    base = "kanban.db"
    assert layout.classify(layout.DATA, base)[0] in RELOCATED_DATA_ROOT_CATEGORIES
    assert {entry.relpath for entry in category_relocations(layout.DATA, None)} >= {base}

    companions = {entry.relpath for entry in adjacent_companions(data_root, base, layout.DATA)}
    assert companions == set(seeded) - {base}, companions
    assert all(entry.merge == "destination-wins" for entry in adjacent_companions(data_root, base, layout.DATA))


def test_the_base_and_its_companions_move_as_a_unit(data_root):
    """The assertion the contract's own generated prose makes — now as behaviour.

    ``scripts/generate_home_layout_contract.py`` already renders this base as "moved to
    ``kanban/kanban.db`` by the relocation that carries its companions with it", so the
    document has been promising this and the mover was not doing it. The companions are
    checked AT the new base's directory, not merely as gone from the root: a copy left in
    ``kanban/`` under a different name, or a base moved alone, is the failure.
    """
    members = _seed_kanban_unit(data_root)

    report = migrate_data_root(data_root, categories=("kanban",))

    assert not report.conflicts, report.conflicts
    destination = _category_destination(data_root, layout.DATA, "kanban.db")
    assert destination == data_root / _declared(layout.DATA, "kanban.db", RELOCATED_DATA_ROOT_CATEGORIES)
    for name, source in members.items():
        moved = destination.parent / name
        assert moved.is_file(), f"{name} did not move into {destination.parent}"
        assert not source.exists(), f"{name} was copied, not moved"
        assert str(source) in report.moved, sorted(report.moved)


def test_the_unit_is_left_whole_when_the_base_cannot_move(data_root):
    """The half of atomicity a rename cannot fake, and the half that is actually reachable.

    A lock file can be held open by a running dispatcher, and on Windows that is what makes a
    move fail — so the base is the member most likely to be refused. The pass moves the
    companions first and the base last precisely so this is recoverable: when the base cannot
    move, the companions are renamed back to the root they no longer hold, and the database is
    left beside its own guards. The other order is prevented by ordering rather than by a
    rollback, because a companion that has not moved yet is still in place.

    The base move is made to fail deterministically here — a non-empty DIRECTORY where the
    database belongs cannot be replaced by a file, so ``merge_tree`` reports the collision it
    would report for a locked source, on every platform.
    """
    members = _seed_kanban_unit(data_root)
    destination = _category_destination(data_root, layout.DATA, "kanban.db")
    destination.mkdir(parents=True)
    (destination / "occupied").write_text("not a database", encoding="utf-8")

    report = migrate_data_root(data_root, categories=("kanban",))

    assert report.conflicts, "a base that could not move must be reported, not swallowed"
    for name, source in members.items():
        assert source.is_file(), f"{name} was left behind by a half-finished unit"
    assert not report.moved, "nothing may be reported as moved when the unit was put back"
    assert any(str(data_root / "kanban.db") in conflict for conflict in report.conflicts), report.conflicts


def test_a_companion_the_destination_already_has_is_not_duplicated(data_root):
    """The merge rule a derived lock gets, asserted on the base's companions too.

    A date merge would unlink the destination and rename the source over it: a new inode while
    the holder still holds the old one, so two processes would each conclude they had
    exclusive access. The destination's lock therefore stays.

    The lock is seeded at the COMPANION's destination — beside the database it will be moved
    to, not inside the database's own path — because seeding it inside would also block the
    base move and prove the rollback instead of the merge rule.
    """
    _seed_kanban_unit(data_root)
    destination = _category_destination(data_root, layout.DATA, "kanban.db")
    destination.parent.mkdir(parents=True)
    held = destination.parent / "kanban.db.init.lock"
    held.write_text("held by the destination", encoding="utf-8")

    report = migrate_data_root(data_root, categories=("kanban",))

    assert not report.conflicts, report.conflicts
    assert held.read_text(encoding="utf-8") == "held by the destination", (
        "the destination's lock was replaced out from under its holder"
    )
    assert not (data_root / "kanban.db.init.lock").exists()


def test_a_sqlite_sidecar_travels_with_the_database_it_belongs_to(data_root):
    """The half of the unit the derived table does not declare.

    The data side declares no ADJACENT rows for its own databases' ``-wal``/``-shm`` because
    the relocation of the database accounts for them — SQLite resolves a sidecar against the
    EXACT database path, so a base that moved and left its WAL behind is not a stray file, it
    is an unopenable pair.
    """
    _seed_kanban_unit(data_root)
    (data_root / "kanban.db-wal").write_bytes(b"")
    assert layout.classify_derived(layout.DATA, "kanban.db-wal") is None, "declared by a row, not by the move"

    migrate_data_root(data_root, categories=("kanban",))

    destination = _category_destination(data_root, layout.DATA, "kanban.db")
    assert (destination.parent / "kanban.db-wal").is_file()
    assert not (data_root / "kanban.db-wal").exists()


def test_auth_lock_is_never_relocated_by_the_data_pass(data_root):
    """The one data-side name the contract declares ADJACENT, and why that is not a bug.

    ``auth.lock`` is ``auth_path.with_suffix(".lock")`` from one derivation site that serves
    the profile store, the machine-wide store and every write-through target, and the data
    root's ``auth.json`` is the machine-wide one — PINNED. A "relocate it, but only for the
    data root" rule would give one lock NAME two spellings depending on which store is being
    guarded, and the desktop's or the gateway's writer would keep reading the other one. So it
    is ADJACENT on both sides, and this asserts that in both directions: the contract does not
    place it, and no relocation list can name it.
    """
    (data_root / "auth.json").write_text("{}", encoding="utf-8")
    (data_root / "auth.lock").write_text(" ", encoding="utf-8")

    assert layout.classify_derived(layout.DATA, "auth.lock") == (None, "auth.json")
    assert layout.classify(layout.DATA, "auth.lock") is None
    assert "auth.lock" in adjacent_derived_names(data_root, layout.DATA)
    assert "auth.lock" not in {entry.relpath for entry in category_relocations(layout.DATA, None)}
    with pytest.raises(KeyError, match="ADJACENT"):
        get_data_root_path("auth.lock", category="state", root=data_root)

    report = migrate_data_root(data_root)
    assert (data_root / "auth.lock").is_file(), "an ADJACENT lock was moved off its store"
    assert str(data_root / "auth.lock") not in set(report.moved) | set(report.merged) | set(report.identical)


# ---------------------------------------------------------------------------
# The migration itself
# ---------------------------------------------------------------------------


def _seed_profile_tree(home: Path) -> list[str]:
    """Populate every home-root entry the contract places under the moved categories."""
    seeded = []
    for entry in category_relocations(layout.PROFILE, None):
        if layout.classify(layout.PROFILE, entry.relpath)[0] not in MOVED_PROFILE_CATEGORIES:
            continue
        src = home / entry.relpath
        if entry.merge == "unit":
            src.mkdir(parents=True)
            (src / "payload.json").write_text(entry.relpath, encoding="utf-8")
        else:
            src.write_text(f"contents of {entry.relpath}", encoding="utf-8")
        seeded.append(entry.relpath)
    return seeded


def test_the_profile_migration_moves_a_populated_tree_and_is_idempotent(home):
    """A populated old tree lands under the contract's destinations, the sources drain, and a
    second run changes nothing — the drained source is the marker, because a marker would be a
    home-root entry this series' own validator reports as undeclared."""
    seeded = _seed_profile_tree(home)
    (home / f"config.yaml.bak-{_VARYING}").write_text("before", encoding="utf-8")
    (home / f"state.db{_VARYING}.bak").write_text("before", encoding="utf-8")
    assert seeded, "nothing to move: the expectation below would be vacuous"

    first = migrate_profile_home(home, categories=MOVED_PROFILE_CATEGORIES)

    assert not first.conflicts, first.conflicts
    assert first.changed
    for name in (*seeded, f"config.yaml.bak-{_VARYING}", f"state.db{_VARYING}.bak"):
        assert (home / _declared(layout.PROFILE, name, MOVED_PROFILE_CATEGORIES)).exists(), (
            f"{name} did not reach its declared home"
        )
        assert not (home / name).exists(), f"{name} was copied, not moved"

    second = migrate_profile_home(home, categories=MOVED_PROFILE_CATEGORIES)
    assert not second.changed
    assert not second.moved and not second.merged and not second.identical


def test_no_logs_entry_is_left_at_the_root(home):
    """What the ``interrupt_debug.log`` reader cannot prove for itself, asserted at the pass.

    Both interrupt writers are ``open(..., "a")`` calls buried in CLI input-loop methods that
    no test can invoke in isolation, so their resolution is asserted through the resolver they
    call. This is the other half: after the pass, the home root holds no ``gateway-starts.log``
    and no ``interrupt_debug.log``, so the writers cannot be appending to a root copy the
    migration believes it has already moved.
    """
    for name in ("gateway-starts.log", "interrupt_debug.log"):
        (home / name).write_text("seeded", encoding="utf-8")

    migrate_profile_home(home, categories=MOVED_PROFILE_CATEGORIES)

    for name in ("gateway-starts.log", "interrupt_debug.log"):
        assert not (home / name).exists(), f"{name} was still at the root after the pass"
        assert (home / _declared(layout.PROFILE, name, MOVED_PROFILE_CATEGORIES)).is_file()


def test_the_data_migration_moves_a_populated_root_and_is_idempotent(data_root):
    """The whole data side in one claim: every declared entry lands, and a second run is a no-op.

    ``kanban.db`` and its two locks are seeded by the unit helper because the base and its
    ADJACENT companions are one move; the rest is seeded by the shape the contract's own
    placement table implies (an entry with no extension is a directory), which is the same
    rule the mover reads its merge mode from.
    """
    _seed_kanban_unit(data_root)
    _seed_sqlite(data_root / "shared-state.db")
    (data_root / "bot_relay").mkdir()
    (data_root / "bot_relay" / "roster.json").write_text("{}", encoding="utf-8")
    (data_root / LOCK).write_text(" ", encoding="utf-8")
    for name in _DATA_RELOCATED:
        if name in {"kanban.db", "bot_relay", LOCK}:
            continue
        (data_root / name).write_text("{}", encoding="utf-8")

    first = migrate_data_root(data_root)

    assert not first.conflicts, first.conflicts
    assert first.changed
    for name in _DATA_RELOCATED:
        declared = _declared(layout.DATA, name, RELOCATED_DATA_ROOT_CATEGORIES)
        assert (data_root / declared).exists(), f"{name} did not reach {declared}"
        assert not (data_root / name).exists(), f"{name} was copied, not moved"

    second = migrate_data_root(data_root)
    assert not second.changed
    assert not second.moved and not second.merged and not second.identical


def test_the_relocation_lists_are_derived_from_the_contract_not_written_out(home):
    """Guards the coverage assertions above.

    If either list ever became a literal, a contract row added for a new subsystem would
    relocate a file no reader had been repointed for and the coverage assertion would be
    checking a list nobody maintains. It also pins the categories this commit took, so a
    future one that adds a category without repointing its readers fails here rather than in
    production.
    """
    for category in MOVED_PROFILE_CATEGORIES:
        for entry in category_relocations(layout.PROFILE, category):
            assert entry.relpath in layout.root_entries(layout.PROFILE)
            assert layout.classify(layout.PROFILE, entry.relpath)[0] == category
    # Seeded, so the derived half of the assertion is not vacuous on a home that never took
    # a pre-update snapshot.
    (home / f"config.yaml.bak-{_VARYING}").write_text("before", encoding="utf-8")
    (home / f"state.db{_VARYING}.bak").write_text("before", encoding="utf-8")
    derived_names = {entry.relpath for entry in derived_relocations(home, layout.PROFILE, BACKUPS)}
    assert derived_names == {f"config.yaml.bak-{_VARYING}", f"state.db{_VARYING}.bak"}, derived_names
    for entry in derived_relocations(home, layout.PROFILE, BACKUPS):
        derived = layout.classify_derived(layout.PROFILE, entry.relpath)
        assert derived is not None and derived[0] is not None
        assert entry.merge == "destination-wins", "a derived row is a lock; a date merge breaks a holder"
    for category in RELOCATED_DATA_ROOT_CATEGORIES:
        for entry in category_relocations(layout.DATA, category):
            assert entry.relpath in layout.root_entries(layout.DATA)
            assert layout.classify(layout.DATA, entry.relpath)[0] == category
    assert set(RELOCATED_PROFILE_CATEGORIES) >= set(MOVED_PROFILE_CATEGORIES)
    assert set(RELOCATED_PROFILE_CATEGORIES) <= set(layout.category_names(layout.PROFILE))
    assert set(RELOCATED_DATA_ROOT_CATEGORIES) <= set(layout.category_names(layout.DATA))


def test_a_pinned_identity_file_is_refused_by_the_relocation_list(home, monkeypatch):
    """The one rule whose breakage is unrecoverable, and the reason the ADJACENT rows matter.

    ``config.yaml`` and the rest are what identity detection reads to answer "is
    this a Hermes home" and "is this a live profile". A migration that swept one up would make
    the profile stop being listed, served and resolvable with ``-p`` — silently, on the first
    start after the update, with no error anywhere. So the guard is a raise, not a filtered
    row, and it raises for the category this commit added readers to.

    ``state.db`` used to be asserted pinned alongside ``config.yaml`` here; it now RELOCATES
    to ``state/``, so the probe is ``config.yaml`` alone.
    """
    pinned = layout.identity_files(layout.PROFILE)
    assert "config.yaml" in pinned
    assert "state.db" not in pinned, "state.db relocates now; it must not be the refusal probe"

    monkeypatch.setitem(layout.PROFILE_ROOT_ENTRIES, "config.yaml", f"{BACKUPS}/config.yaml")
    with pytest.raises(ValueError, match="config.yaml"):
        category_relocations(layout.PROFILE, BACKUPS)
    with pytest.raises(ValueError, match="config.yaml"):
        migrate_category_root(home, category=BACKUPS)
    assert (home / "config.yaml").is_file(), "the pinned file must survive a refused pass"


def test_a_home_with_no_relocated_entries_is_left_untouched(home):
    """The steady state every later start pays for: one probe per entry, nothing moved, nothing
    created. A migration that materialised a lazy ``backups/`` on the way would teach users to
    look in an empty place."""
    before = sorted(entry.name for entry in home.iterdir())

    for category in MOVED_PROFILE_CATEGORIES:
        report = migrate_category_root(home, category=category)
        assert not report.changed
        assert not report.conflicts, report.conflicts

    assert sorted(entry.name for entry in home.iterdir()) == before


def test_category_destination_is_the_one_place_both_relocation_shapes_resolve(data_root):
    """A literal row and a derived pattern must never resolve through different rules — which
    is the drift this whole series is about, and the reason the unit move asks this helper."""
    for name in _DATA_RELOCATED:
        expected = data_root / _declared(layout.DATA, name, RELOCATED_DATA_ROOT_CATEGORIES)
        assert _category_destination(data_root, layout.DATA, name) == expected
