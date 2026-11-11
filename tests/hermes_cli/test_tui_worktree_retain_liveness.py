"""The retained worktree's lock reason carries the STORE as its liveness key.

``hermes --tui -w`` re-locks the checkout it keeps with ``hermes session=<id> db=<path>``
(``hermes_cli/worktree_ops._retain_worktree_for_session``). A later prune reads that
``db=`` back (``_worktree_lock_is_live``) and asks the store it names whether a resumable
session still works inside the tree. So the path the launcher records is not a label: it
is the query the pruner will run.

Naming the wrong store is therefore not a cosmetic slip. On a home holding BOTH copies
the generic resolver hands out the populated ROOT copy while the session lives in the
DESTINATION one; the prune would then read a store without the session, call the tree
dead and reap a checkout a live session still uses.

These tests pin the key end to end: what the launcher records, what the prune reads back,
and what that store answers.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from hermes_cli import main_tui_launch, worktree_ops
from hermes_constants import get_hermes_home
from hermes_state import SessionDB, default_db_path_for


@pytest.fixture
def both_copies_home(tmp_path, monkeypatch):
    """A home with the session in the DESTINATION store and a stale copy at the root.

    The root copy is a real database without the session, so reading it answers
    "no live session here" instead of failing to open: the two answers differ, which is
    what makes the recorded path observable.
    """
    home = tmp_path / "profile"
    (home / "state").mkdir(parents=True)
    destination = home / "state" / "state.db"
    root_copy = home / "state.db"
    SessionDB(db_path=destination).close()
    SessionDB(db_path=root_copy).close()
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home, destination, root_copy


@pytest.fixture
def tree(tmp_path):
    """A checkout the session still works in (its cwd is inside the tree)."""
    path = tmp_path / "worktree"
    path.mkdir()
    return path.resolve()


def _session_in(store: Path, session_id: str, cwd: Path) -> None:
    db = SessionDB(db_path=store)
    try:
        db.create_session(session_id, "tui", cwd=str(cwd))
        db.append_message(session_id, "user", "keep my checkout")
    finally:
        db.close()


def _launch_and_record_retain(monkeypatch, wt_info: dict) -> dict:
    """Drive the TUI launcher's quit path and return what the retain was handed."""
    recorded: dict = {}

    def _retain(repo_root, path, session_id, db_path):
        recorded.update(repo_root=repo_root, path=path, session_id=session_id, db_path=Path(db_path))
        return True

    monkeypatch.setattr(worktree_ops, "_retain_worktree_for_session", _retain)
    monkeypatch.setattr(main_tui_launch, "_setup_tui_worktree", lambda: wt_info)
    monkeypatch.setattr(main_tui_launch, "_make_tui_argv", lambda *_: (["node"], Path(".")))
    monkeypatch.setattr(main_tui_launch, "_print_tui_exit_summary", lambda *_: None)

    def _ink(_argv, cwd=None, env=None):
        Path(env["HERMES_TUI_ACTIVE_SESSION_FILE"]).write_text(json.dumps({"session_id": "tui-1"}))
        return 0

    monkeypatch.setattr(main_tui_launch.subprocess, "call", _ink)
    with pytest.raises(SystemExit):
        main_tui_launch._launch_tui(worktree=True)
    return recorded


def test_the_retained_lock_names_the_store_the_prune_reads_back(both_copies_home, tree, monkeypatch):
    """The key the launcher records is the store the session actually lives in."""
    _home, destination, root_copy = both_copies_home
    _session_in(destination, "tui-1", tree)

    recorded = _launch_and_record_retain(
        monkeypatch, {"path": str(tree), "repo_root": str(tree.parent), "branch": "hermes/x"}
    )

    assert recorded["db_path"] == destination
    # The prune reads that key back and asks the store it names.
    assert worktree_ops._retained_tree_is_live(str(recorded["db_path"]), str(tree)) is True
    # The stale root copy answers differently: recording it would have the prune reap the tree.
    assert worktree_ops._retained_tree_is_live(str(root_copy), str(tree)) is False


def test_the_recorded_key_is_the_store_the_launcher_writes(both_copies_home, tree, monkeypatch):
    """The recorded path is where the launcher's own store lives (the ladder's answer)."""
    _home, destination, _root_copy = both_copies_home
    _session_in(destination, "tui-1", tree)

    recorded = _launch_and_record_retain(
        monkeypatch, {"path": str(tree), "repo_root": str(tree.parent), "branch": "hermes/x"}
    )

    assert recorded["db_path"] == default_db_path_for(get_hermes_home()) == destination


def test_a_retained_tree_is_kept_while_its_session_resumes(both_copies_home, tree, monkeypatch):
    """End to end: the key names the live store, so the prune keeps the checkout.

    The prune's own liveness query runs against the recorded path; with the stale root
    copy named instead, the same tree would be judged dead.
    """
    _home, destination, root_copy = both_copies_home
    _session_in(destination, "tui-1", tree)

    recorded = _launch_and_record_retain(
        monkeypatch, {"path": str(tree), "repo_root": str(tree.parent), "branch": "hermes/x"}
    )

    # What the prune will do with the tree, given the key the launcher recorded.
    live = worktree_ops._retained_tree_is_live(str(recorded["db_path"]), str(tree))
    assert live is True, "the recorded key must resolve to the store holding the session"
    assert worktree_ops._retained_tree_is_live(str(root_copy), str(tree)) is False