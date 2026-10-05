"""``session.list`` reads ``sessions.show_subagents`` from the STORE's profile home.

On a migrated profile the store is ``<profile>/state/state.db``, so the store's parent is the
declared ``state`` CATEGORY. Reading the config there found no ``config.yaml`` and returned
``DEFAULT_CONFIG``, and the RPC handed every desktop session picker a list with the delegate runs
missing — on every migrated profile, with no error. The observable is the RPC's own row set, so
this drives the real method against a real store in the migrated shape.
"""

import pytest

import tui_gateway.server as srv
import tui_gateway.methods_session  # noqa: F401  (registers the RPC methods)
from hermes_state import SessionDB


@pytest.fixture
def migrated_store(tmp_path, _isolate_hermes_home):
    """A profile home in the migrated shape: ``state/state.db``, config one level up."""
    home = tmp_path / "profiles" / "creator"
    (home / "state").mkdir(parents=True)
    (home / "config.yaml").write_text("sessions:\n  show_subagents: true\n", encoding="utf-8")

    db = SessionDB(home / "state" / "state.db")
    db.create_session(session_id="chat", source="desktop", model="m")
    db._conn.execute("UPDATE sessions SET message_count = 1 WHERE id = ?", ("chat",))
    db.create_session(session_id="chat-sub", source="desktop", model="m", parent_session_id="chat",
                      model_config={"_delegate_from": "chat"})
    db._conn.execute("UPDATE sessions SET message_count = 1 WHERE id = ?", ("chat-sub",))
    db._conn.commit()

    srv._get_db = lambda: db
    try:
        yield db
    finally:
        db.close()
        srv._get_db = None


def test_delegate_runs_reach_the_picker_when_the_profiles_config_turns_them_on(migrated_store):
    """The migrated shape resolves the profile, so the declared setting is honoured."""
    envelope = srv._methods["session.list"](1, {})
    assert "error" not in envelope, envelope
    assert {row["id"] for row in envelope["result"]["sessions"]} == {"chat", "chat-sub"}


def test_a_store_without_a_path_keeps_the_default_shape(tmp_path, _isolate_hermes_home):
    """The other half of the rule: no store path means no profile config, so nothing is widened."""
    db = SessionDB(tmp_path / "state.db")
    db.create_session(session_id="chat", source="desktop", model="m")
    db._conn.execute("UPDATE sessions SET message_count = 1 WHERE id = ?", ("chat",))
    db.create_session(session_id="chat-sub", source="desktop", model="m", parent_session_id="chat",
                      model_config={"_delegate_from": "chat"})
    db._conn.execute("UPDATE sessions SET message_count = 1 WHERE id = ?", ("chat-sub",))
    db._conn.commit()
    srv._get_db = lambda: db
    try:
        envelope = srv._methods["session.list"](1, {})
    finally:
        db.close()
        srv._get_db = None
    assert "error" not in envelope, envelope
    assert {row["id"] for row in envelope["result"]["sessions"]} == {"chat"}
