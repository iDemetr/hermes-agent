"""Every CLI reader opens the profile store through the home-layout contract.

The store lives at ``<home>/state/state.db`` under the contract, but a reader that
joins the home root spells ``<home>/state.db``: on a migrated home it reads or
creates the pre-move file. These tests pin one MIGRATED home per touched reader
(``state/state.db`` exists, the root ``state.db`` does not) and assert the path
handed to the consumer is the canonical one.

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

from pathlib import Path
from types import SimpleNamespace

import pytest

import agent.insights
import cli
import hermes_cli._subprocess_compat as subprocess_compat
import hermes_cli.anon_auth as anon_auth
import hermes_cli.worktree_ops as worktree_ops
import hermes_state
from hermes_cli import (
    gateway_session_store,
    main,
    main_agent_cmds,
    main_tui_launch,
    sessions_cmd,
    status,
    terminal_breadcrumbs,
    tui_worktree_resume,
    welcome_trial,
)


class _RecordingSessionDB:
    """Stand-in for ``SessionDB`` that records the ``db_path`` a reader chose."""

    instances: list["_RecordingSessionDB"] = []

    def __init__(self, db_path=None, read_only=False, **kwargs):
        self.db_path = Path(db_path) if db_path is not None else None
        self.read_only = read_only
        self.closed = False
        type(self).instances.append(self)

    def close(self) -> None:
        self.closed = True

    def list_gateway_sessions(self, active_only=False):
        return []

    def get_session(self, session_id):
        return None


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
    """A home holding BOTH copies: the stale root spelling and the destination."""
    home = tmp_path / "profile"
    (home / "state").mkdir(parents=True)
    destination = home / "state" / "state.db"
    destination.write_bytes(b"")
    (home / "state.db").write_bytes(b"ROOT-COPY")
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home, destination


@pytest.fixture
def recording_db(monkeypatch):
    _RecordingSessionDB.instances = []
    monkeypatch.setattr(hermes_state, "SessionDB", _RecordingSessionDB)
    return _RecordingSessionDB


def test_gateway_session_store_reads_contract_path(migrated_home, recording_db):
    _, db = migrated_home
    store = gateway_session_store.GatewaySessionStore(connection=object())

    store._db()

    assert recording_db.instances[-1].db_path == db


def test_reader_prefers_destination_when_both_copies_exist(both_copies_home, recording_db):
    """A populated ROOT copy must not win for a store reader: destination first."""
    _, destination = both_copies_home
    store = gateway_session_store.GatewaySessionStore(connection=object())

    store._db()

    assert recording_db.instances[-1].db_path == destination


def test_main_session_db_reads_contract_path(migrated_home, recording_db):
    _, db = migrated_home
    with main._session_db() as reader:
        assert reader is not None

    assert recording_db.instances[-1].db_path == db


def test_cmd_insights_reads_contract_path(migrated_home, recording_db, monkeypatch):
    _, db = migrated_home

    class _Engine:
        def __init__(self, session_db):
            self.session_db = session_db

        def generate(self, **_kwargs):
            return object()

        def format_terminal(self, _report):
            return ""

    monkeypatch.setattr(agent.insights, "InsightsEngine", _Engine)

    main_agent_cmds.cmd_insights(SimpleNamespace(days=7, source=None))

    assert recording_db.instances[-1].db_path == db


def test_tui_exit_summary_reads_contract_path(migrated_home, recording_db):
    _, db = migrated_home

    # ``get_session`` on the recorder returns None, so the summary stops after opening.
    main_tui_launch._print_tui_exit_summary("sess-1")

    assert recording_db.instances[-1].db_path == db


def test_tui_worktree_creation_names_contract_path(migrated_home, monkeypatch):
    _, db = migrated_home
    captured = {}

    monkeypatch.setattr(cli, "_git_repo_root", lambda: None)

    def _fake_setup_worktree(*, retain_db=None):
        captured["retain_db"] = retain_db
        return {"path": "tree"}

    monkeypatch.setattr(cli, "_setup_worktree", _fake_setup_worktree)

    assert main_tui_launch._setup_tui_worktree() == {"path": "tree"}
    assert captured["retain_db"] == db


def test_remove_idle_clean_worktree_checks_contract_path(
    migrated_home, tmp_path, monkeypatch
):
    _, db = migrated_home
    tree = tmp_path / "tree"
    tree.mkdir()
    captured = {}

    def _live(db_path, path, pending_only=False):
        captured["db_path"] = Path(db_path)
        return True  # still in use -> the tree is kept, nothing else runs

    monkeypatch.setattr(worktree_ops, "_retained_tree_is_live", _live)

    assert main_tui_launch._remove_idle_clean_tui_worktree({"path": str(tree)}) is False
    assert captured["db_path"] == db


def test_cmd_sessions_opens_contract_path(migrated_home, monkeypatch):
    _, db = migrated_home
    captured = {}

    class _RefusingSessionDB:
        def __init__(self, db_path=None, read_only=False, **_kwargs):
            captured["db_path"] = Path(db_path)
            raise RuntimeError("stop here: the path is what this test pins")

    monkeypatch.setattr(hermes_state, "SessionDB", _RefusingSessionDB)

    # The open failure takes the "could not open" branch (the path exists), which is
    # enough: the store path was already handed to SessionDB.
    assert sessions_cmd.cmd_sessions(SimpleNamespace(sessions_action="list")) == 1
    assert captured["db_path"] == db


def test_status_sessions_read_contract_path(migrated_home, recording_db):
    _, db = migrated_home

    status._render_sessions(None)

    assert recording_db.instances[-1].db_path == db


def test_terminal_breadcrumb_reads_contract_path(migrated_home, recording_db, monkeypatch):
    _, db = migrated_home
    monkeypatch.setattr(terminal_breadcrumbs, "is_enabled", lambda: True)
    monkeypatch.setattr(
        terminal_breadcrumbs, "read_breadcrumb", lambda: {"session_id": "sess-1"}
    )

    # ``get_session`` returns None -> the breadcrumb is refused, after the open.
    assert terminal_breadcrumbs.resolve_breadcrumb_session() is None
    assert recording_db.instances[-1].db_path == db


def test_recreate_tui_worktree_retains_contract_path(migrated_home, tmp_path, monkeypatch):
    _, db = migrated_home
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    tree = repo / ".worktrees" / "wt"
    captured = {}

    monkeypatch.setattr(
        tui_worktree_resume,
        "_recorded_tree_for",
        lambda cwd: {"repo_root": str(repo), "path": str(tree), "branch": "topic/x"},
    )
    monkeypatch.setattr(subprocess_compat, "noninteractive_repo_git_env", lambda r: {})
    monkeypatch.setattr(worktree_ops, "_git_quiet", lambda *a, **k: None)
    monkeypatch.setattr(tui_worktree_resume, "_branch_exists", lambda r, b: True)
    monkeypatch.setattr(
        worktree_ops, "_git", lambda *a, **k: SimpleNamespace(returncode=0, stderr="")
    )
    monkeypatch.setattr(worktree_ops, "_copy_worktree_includes", lambda *a, **k: None)

    def _retain(repo_root, path, session_id, db_path):
        captured["db_path"] = Path(db_path)

    monkeypatch.setattr(worktree_ops, "_retain_worktree_for_session", _retain)

    assert tui_worktree_resume.recreate_tui_worktree(
        str(tmp_path / "gone"), "sess-1"
    ) == str(tree)
    assert captured["db_path"] == db


def test_welcome_grandfather_reads_contract_path(migrated_home, monkeypatch):
    _, db = migrated_home
    seen = []

    monkeypatch.setattr(anon_auth, "on_local_desktop_backend", lambda: True)
    monkeypatch.setattr(anon_auth, "current_nous_state", lambda: {})
    monkeypatch.setattr(anon_auth, "is_guest_state", lambda state: True)

    def _chatted(db_path):
        seen.append(Path(db_path))
        return False  # "no welcome chat": the resolver call is what this test pins

    monkeypatch.setattr(welcome_trial, "_chatted_on_welcome", _chatted)

    assert welcome_trial.grandfather_existing_guest() is False
    assert seen == [db]
