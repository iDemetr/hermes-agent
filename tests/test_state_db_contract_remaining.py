"""Every remaining state.db reader outside the CLI opens the profile store through the contract.

The store lives at ``<home>/state/state.db`` under the contract, but a reader that
joins the home root spells ``<home>/state.db``: on a migrated home it reads (or
creates) the pre-move file. These tests pin one MIGRATED home per touched reader
(``state/state.db`` exists, the root ``state.db`` does not) and assert the path the
consumer actually receives is the canonical one.

The sites span ``acp_adapter/``, ``tools/`` and ``cron/``, so this module sits at
the root of ``tests/`` rather than under one source-tree directory (tests/AGENTS.md
placement rule: it mirrors no single top-level source dir).

The store's own ladder (``hermes_state.default_db_path_for(get_hermes_home())``,
the ambient twin of ``_default_db_path()``) is what these readers must use:
destination ``state/state.db`` first, and the ROOT spelling only when there is no
destination copy (fresh home, before the migration moves it).
``hermes_constants.get_hermes_home_path`` is the wrong resolver here -- its
root-copy-wins rule is a migration fallback that fires on ANY populated root file,
migrated or not, so a home holding both copies would be read from the stale root
store. That both-copies case is pinned below by one representative reader.
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import acp_adapter.catalog as acp_catalog
import acp_adapter.gateway_server as gateway_server
import acp_adapter.session as acp_session
from acp_adapter import gateway_session_meta
import cron.bot_chat_legacy as bot_chat_legacy
import hermes_state
import hermes_state_registry
import hermes_cli.observability.shared_metrics_snapshot as shared_metrics
import hermes_cli.prune_advisor as prune_advisor
import hermes_cli.update_downgrade_guard as guard
import tools.session_search_tool as session_search_tool
import tools.tool_result_storage as tool_result_storage
from tools import delegate_tool


class _StopAtThePath(Exception):
    """Raised by a stubbed reader to end the call at the point it was handed a path."""


class _RecordingSessionDB:
    """Stand-in for ``SessionDB`` that records the ``db_path`` a reader chose."""

    instances: list["_RecordingSessionDB"] = []

    def __init__(self, db_path=None, read_only=False, **_kwargs):
        self.db_path = Path(db_path) if db_path is not None else None
        self.read_only = read_only
        type(self).instances.append(self)

    def close(self) -> None:
        pass


@pytest.fixture
def migrated_home(tmp_path, monkeypatch):
    """A migrated profile home: only ``state/state.db`` exists."""
    home = tmp_path / "profile"
    (home / "state").mkdir(parents=True)
    db = home / "state" / "state.db"
    db.write_bytes(b"")
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home, db


@pytest.fixture
def both_copies_home(tmp_path, monkeypatch):
    """A home holding BOTH copies: a junk root spelling and the destination store."""
    home = tmp_path / "profile"
    (home / "state").mkdir(parents=True)
    destination = home / "state" / "state.db"
    destination.write_bytes(b"")
    (home / "state.db").write_bytes(b"ROOT-COPY")  # plausible-but-stale bytes
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home, destination


@pytest.fixture
def migrated_sqlite_home(tmp_path, monkeypatch):
    """A migrated home whose ``state/state.db`` is a real, queryable SQLite file."""
    home = tmp_path / "profile"
    (home / "state").mkdir(parents=True)
    db = home / "state" / "state.db"
    return home, db


def _create_messages_db(db: Path, contents: list[str]) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute("CREATE TABLE messages (content TEXT, api_content TEXT)")
        conn.executemany("INSERT INTO messages VALUES (?, NULL)", [(c,) for c in contents])
        conn.commit()
    finally:
        conn.close()


def _create_sessions_db(db: Path, started_at: float, *, ledger: bool) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, started_at REAL)")
        conn.execute("INSERT INTO sessions VALUES ('s1', ?)", (started_at,))
        if ledger:
            conn.execute("CREATE TABLE session_admissions (id TEXT PRIMARY KEY)")
        conn.commit()
    finally:
        conn.close()


# ---- acp_adapter -----------------------------------------------------------


def test_acp_catalog_rows_reads_contract_path(migrated_home, monkeypatch):
    _, db = migrated_home
    seen = []
    monkeypatch.setattr(acp_catalog, "read_catalog_rows", lambda path: seen.append(Path(path)) or {})

    # No injected db: the reader resolves the ambient profile's store itself.
    assert acp_session.SessionManager()._catalog_rows() == {}
    assert seen == [db]


def test_gateway_list_sessions_reads_contract_path(migrated_home, monkeypatch):
    home, db = migrated_home
    seen = []
    monkeypatch.setattr(acp_catalog, "catalog_sessions", lambda path, cwd=None: seen.append(Path(path)) or [])

    agent = object.__new__(gateway_server.GatewayACPAgent)
    # ``_home`` is the profile HOME ROOT (gateway_profile_home -> "the home itself"),
    # not a category dir; the three state.db joins in this class must resolve from it.
    agent._home = home

    reply = asyncio.run(agent.list_sessions())
    assert seen == [db]
    assert reply.sessions == []


def test_gateway_session_fields_reads_contract_path(migrated_home, monkeypatch):
    """The attach's provenance lookup opens the store through the ladder.

    ``_session_fields`` answers the editor's reply with the session's provenance, read
    from the store. Naming the root copy on a migrated home reads a file the store
    never wrote: the reply carries no lineage at all.
    """
    home, db = migrated_home
    seen = []

    def _provenance(path, acp_session_id, session_id):
        seen.append(Path(path))

    monkeypatch.setattr(gateway_session_meta, "model_state", lambda info: None)
    monkeypatch.setattr(gateway_session_meta, "provenance_meta", _provenance)

    agent = object.__new__(gateway_server.GatewayACPAgent)
    agent._home = home
    agent._conn = None
    agent._titles = {}
    agent._modes = {}

    asyncio.run(agent._session_fields("s1", {}, "s1"))
    assert seen == [db]


def test_gateway_resume_reads_contract_path(migrated_home, monkeypatch):
    """The resume's logical-id lookup opens the store through the ladder.

    ``_resume`` maps the id the editor holds onto the logical session the authority
    runs. That mapping is read from the store, so a root-joined path makes the editor
    address a physical segment as if it were the conversation.
    """
    home, db = migrated_home
    seen = []

    def _logical(path, session_id):
        seen.append(Path(path))
        raise _StopAtThePath

    monkeypatch.setattr(acp_catalog, "logical_session_id", _logical)

    agent = object.__new__(gateway_server.GatewayACPAgent)
    agent._home = home

    async def _client():
        return object()

    agent._client = _client

    with pytest.raises(_StopAtThePath):
        asyncio.run(agent._resume("/tmp", "held-1", []))
    assert seen == [db]


# ---- tools -----------------------------------------------------------------


def test_session_search_opens_contract_path(migrated_home, monkeypatch):
    _, db = migrated_home
    _RecordingSessionDB.instances = []
    monkeypatch.setattr(hermes_state, "SessionDB", _RecordingSessionDB)
    monkeypatch.setattr(hermes_state_registry, "release_or_close", lambda _db: None)
    monkeypatch.setattr(session_search_tool, "_dispatch", lambda *a, **k: "ok")

    assert session_search_tool.session_search(query="anything") == "ok"
    assert [inst.db_path for inst in _RecordingSessionDB.instances] == [db]


def test_spillover_sweep_reads_contract_path(migrated_sqlite_home):
    home, db = migrated_sqlite_home
    _create_messages_db(db, ["<persisted-output>spillover/a.txt</persisted-output>"])
    spill_dir = home / "cache" / "spillover"
    spill_dir.mkdir(parents=True)

    # The cleanup sweep hands the HOME-style spill dir (get_spillover_dir).
    assert tool_result_storage.referenced_spillover_names(spill_dir) == {"a.txt"}


def test_spillover_sweep_accepts_db_derived_spill_dir(migrated_sqlite_home):
    home, db = migrated_sqlite_home
    _create_messages_db(db, ["spillover/b.txt"])
    # hermes_state_media derives the dir from the store itself and hands the store too.
    spill_dir = db.parent / "cache" / "spillover"
    spill_dir.mkdir(parents=True)

    assert tool_result_storage.referenced_spillover_names(spill_dir, db_path=db) == {"b.txt"}


def test_parent_live_home_strips_the_category(migrated_home):
    home, db = migrated_home
    parent = SimpleNamespace(_session_db=SimpleNamespace(db_path=db))
    assert delegate_tool._parent_live_home(parent) == home


def test_parent_live_home_keeps_a_legacy_root_store(tmp_path):
    home = tmp_path / "profile"
    parent = SimpleNamespace(_session_db=SimpleNamespace(db_path=home / "state.db"))
    assert delegate_tool._parent_live_home(parent) == home


def test_parent_live_home_handles_a_home_literally_named_state(tmp_path):
    """A profile home named ``state`` must not lose its own name to the ``state/`` tail."""
    home = tmp_path / "state"
    home.mkdir()
    (home / "config.yaml").write_text("profile: state\n", encoding="utf-8")
    parent = SimpleNamespace(_session_db=SimpleNamespace(db_path=home / "state.db"))

    assert delegate_tool._parent_live_home(parent) == home


# ---- cron ------------------------------------------------------------------


def test_bot_chat_legacy_finds_the_contract_store(migrated_home, monkeypatch):
    home, _db = migrated_home
    from tools import bot_live_delivery

    monkeypatch.setattr(bot_live_delivery, "find_canonical_live_owner", lambda _home: None)
    record = {"id": "r1", "home": str(home), "content": "hello", "job": {"id": "j", "name": "n"},
              "status": "queued"}

    # A missing root state.db used to mark the record ambiguous; on a migrated home
    # the owner exists, so the record is left queued for a later tick instead.
    assert bot_chat_legacy._dispose(Path("r1.json"), record) is False
    assert record["status"] == "queued"
    assert "error" not in record


# ---- hermes_cli ------------------------------------------------------------


def test_install_age_reads_contract_path(migrated_sqlite_home):
    home, db = migrated_sqlite_home
    _create_sessions_db(db, 1234.0, ledger=False)
    shared_metrics._first_session_at.pop(str(home), None)

    assert shared_metrics._first_session_started_at(home) == 1234.0


def test_install_age_prefers_destination_when_both_copies_exist(both_copies_home):
    """A populated ROOT copy must not win for a store reader: destination first.

    The destination is a real store; the root copy is junk. Reading the root would
    either raise (``sqlite3.Error``) or miss the row, so only the ladder choice passes.
    """
    home, destination = both_copies_home
    _create_sessions_db(destination, 4321.0, ledger=False)
    shared_metrics._first_session_at.pop(str(home), None)

    assert shared_metrics._first_session_started_at(home) == 4321.0


def test_prune_disk_snapshot_measures_contract_path(migrated_home):
    home, db = migrated_home
    db.write_bytes(b"x" * 64)

    snap = prune_advisor.disk_snapshot(home)
    assert snap is not None
    assert snap.db_bytes == 64


def test_prune_advise_opens_contract_path(migrated_home, monkeypatch):
    home, db = migrated_home
    seen = []

    class _Refusing:
        def __init__(self, db_path=None, read_only=False):
            seen.append(Path(db_path))
            raise RuntimeError("stop here: the path is what this test pins")

    monkeypatch.setattr(hermes_state, "SessionDB", _Refusing)
    monkeypatch.setattr(prune_advisor, "should_ask", lambda home=None: SimpleNamespace(db_bytes=4096))
    monkeypatch.setattr(prune_advisor, "_effective_sessions", lambda home=None: {})

    assert prune_advisor.advise(home).estimate_ok is False
    assert seen == [db]


def test_downgrade_guard_probes_contract_path(migrated_home, monkeypatch):
    home, db = migrated_home
    seen = []
    monkeypatch.setattr(guard, "_named_profile", lambda _home: "")
    monkeypatch.setattr("hermes_cli.backup._sibling_profile_homes", lambda _home: [])
    monkeypatch.setattr(guard, "_has_ledger_rows", lambda path: seen.append(Path(path)) or False)
    monkeypatch.setattr(guard, "target_predates_runtime", lambda *a: False)

    assert guard.downgrade_refusal(None, Path("."), "deadbeef", home=home) is None
    assert seen == [db]


def test_pre_runtime_snapshot_reads_the_state_spelling(tmp_path):
    home = tmp_path / "profile"
    snap = home / "backups" / "20260101-000000-pre-update"
    (snap / "state").mkdir(parents=True)
    _create_sessions_db(snap / "state" / "state.db", 1.0, ledger=False)

    assert guard._pre_runtime_snapshot(home) == snap.name


def test_pre_runtime_snapshot_reads_the_legacy_root_spelling(tmp_path):
    """A snapshot taken BEFORE the migration has no ``state/`` dir: the store sits at the
    snapshot root, and the guard must still name it as the recovery point."""
    home = tmp_path / "profile"
    snap = home / "backups" / "20260101-000000-pre-update"
    snap.mkdir(parents=True)
    _create_sessions_db(snap / "state.db", 1.0, ledger=False)

    assert guard._pre_runtime_snapshot(home) == snap.name
