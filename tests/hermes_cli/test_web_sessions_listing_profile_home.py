"""``/api/sessions`` reads ``sessions.show_subagents`` from the STORE's profile home.

The router resolved that home as ``<store>.parent``, which on a migrated profile is the declared
``state`` CATEGORY directory. No ``config.yaml`` lives there, so ``load_config_readonly()``
returned ``DEFAULT_CONFIG`` and the desktop's own list dropped every delegate run — silently, on
every migrated profile. The observable is the endpoint's own row set, driven through the real
handler with a real store in the migrated shape.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def migrated_store(tmp_path, monkeypatch):
    """A profile home in the migrated shape, served through the router's real late-bound seams."""
    from hermes_cli.web_routers import sessions as router
    from hermes_state import SessionDB

    home = tmp_path / "profiles" / "creator"
    (home / "state").mkdir(parents=True)
    (home / "config.yaml").write_text("sessions:\n  show_subagents: true\n", encoding="utf-8")

    db = SessionDB(db_path=home / "state" / "state.db")
    db.create_session(session_id="chat", source="desktop", model="m")
    db._conn.execute("UPDATE sessions SET message_count = 1 WHERE id = ?", ("chat",))
    db.create_session(session_id="chat-sub", source="desktop", model="m", parent_session_id="chat",
                      model_config={"_delegate_from": "chat"})
    db._conn.execute("UPDATE sessions SET message_count = 1 WHERE id = ?", ("chat-sub",))
    db._conn.commit()

    monkeypatch.setattr(router, "_maybe_auto_archive_for_profile", lambda profile: None)
    monkeypatch.setattr(
        router, "_open_session_db_for_profile",
        lambda profile, read_only=False: db)
    monkeypatch.setattr(router, "_session_db_path_for_profile", lambda profile: db.db_path)
    yield db
    db.close()


def _list() -> dict:
    from hermes_cli.web_routers.sessions import get_sessions

    return get_sessions(limit=50, offset=0, min_messages=0, archived="exclude", order="created",
                        source=None, sources=None, exclude_sources=None, cwd_prefix=None,
                        full=False, profile=None)


def test_delegate_runs_reach_the_list_when_the_profiles_config_turns_them_on(migrated_store):
    payload = _list()
    assert {row["id"] for row in payload["sessions"]} == {"chat", "chat-sub"}


def test_a_source_scoped_slice_keeps_its_shape_even_on_a_migrated_store(migrated_store):
    """The widening is config-gated, not universal: the cron slice still excludes subagents."""
    from hermes_cli.web_routers.sessions import get_sessions

    payload = get_sessions(limit=50, offset=0, min_messages=0, archived="exclude", order="created",
                           source="cron", sources=None, exclude_sources=None, cwd_prefix=None,
                           full=False, profile=None)
    assert payload["sessions"] == []


def test_a_store_that_is_not_under_a_profile_keeps_the_default_listing(tmp_path, monkeypatch):
    """An external store (``hermes sessions --db <other>``) has no profile config; nothing widens."""
    from hermes_cli.web_routers import sessions as router
    from hermes_state import SessionDB

    db = SessionDB(db_path=tmp_path / "elsewhere" / "state.db")
    db.create_session(session_id="chat", source="desktop", model="m")
    db._conn.execute("UPDATE sessions SET message_count = 1 WHERE id = ?", ("chat",))
    db.create_session(session_id="chat-sub", source="desktop", model="m", parent_session_id="chat",
                      model_config={"_delegate_from": "chat"})
    db._conn.execute("UPDATE sessions SET message_count = 1 WHERE id = ?", ("chat-sub",))
    db._conn.commit()
    monkeypatch.setattr(router, "_maybe_auto_archive_for_profile", lambda profile: None)
    monkeypatch.setattr(router, "_open_session_db_for_profile", lambda profile, read_only=False: db)
    monkeypatch.setattr(router, "_session_db_path_for_profile", lambda profile: db.db_path)
    try:
        payload = _list()
    finally:
        db.close()
    assert {row["id"] for row in payload["sessions"]} == {"chat"}
