"""The sidebar must read a store from the location the contract puts it in.

``hermes_home_layout.PROFILE_ROOT_ENTRIES`` relocates ``state.db`` into the ``state``
category, and that row names the ladder every reader is supposed to have grown
(``hermes_state._STATE_DB_CANDIDATES``). The batched sidebar route kept the
pre-relocation spelling, so on a home the migration already moved it asked
``(<home>/state.db).exists()``, got False, ``continue``d past every profile, and
answered 200 with empty slices and ``errors: []`` — a successful read of nothing,
which is why the desktop painted an empty sidebar and offered no Retry.
"""

import pytest


@pytest.fixture(autouse=True)
def _uncached_sidebar(monkeypatch):
    from hermes_cli.web_routers import profiles as profiles_routes

    monkeypatch.setattr(profiles_routes, "_SIDEBAR_CACHE_TTL_SECONDS", 0.0)
    profiles_routes._sidebar_profile_cache_clear()
    profiles_routes._profile_read_warned.clear()


@pytest.fixture(autouse=True)
def _fresh_heal_latch(monkeypatch):
    from hermes_cli import web_server_sessions as sessions_mod

    monkeypatch.setattr(sessions_mod, "_session_db_heal_exhausted", set())
    monkeypatch.setattr(sessions_mod, "_session_db_heal_warned", set())


@pytest.fixture
def profiles_on_disk(tmp_path, monkeypatch, _isolate_hermes_home):
    from hermes_cli import profiles
    from hermes_constants import get_hermes_home

    default_home = get_hermes_home()
    profiles_root = default_home / "profiles"
    worker_home = profiles_root / "worker"
    for home in (default_home, worker_home):
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(profiles, "_get_default_hermes_home", lambda: default_home)
    monkeypatch.setattr(profiles, "_get_profiles_root", lambda: profiles_root)
    return {"default": default_home, "worker": worker_home}


@pytest.fixture
def client(monkeypatch, profiles_on_disk):
    try:
        from starlette.testclient import TestClient
    except ImportError:
        pytest.skip("fastapi/starlette not installed")

    import hermes_state
    from hermes_cli.web_server import _SESSION_HEADER_NAME, _SESSION_TOKEN, app
    from hermes_constants import get_hermes_home

    monkeypatch.setattr(hermes_state, "DEFAULT_DB_PATH", get_hermes_home() / "state.db")
    http = TestClient(app)
    http.headers[_SESSION_HEADER_NAME] = _SESSION_TOKEN
    return http


def _migrated_store(home):
    """The store where the contract puts it once the migration pass has run."""
    store = home / "state" / "state.db"
    store.parent.mkdir(parents=True, exist_ok=True)
    return store


def _seed_session(store, session_id, *, source="desktop"):
    from hermes_state import SessionDB

    db = SessionDB(db_path=store)
    try:
        db.create_session(session_id, source=source)
        db.append_message(session_id=session_id, role="user", content="hi")
    finally:
        db.close()


def _sidebar(client, profile):
    return client.get(
        "/api/profiles/sessions/sidebar",
        params={"recents_profile": profile},
    ).json()


def test_migrated_store_is_read_not_skipped_as_absent(client, profiles_on_disk):
    home = profiles_on_disk["worker"]
    _seed_session(_migrated_store(home), "worker-chat")
    assert not (home / "state.db").exists(), "the root spelling must stay absent"

    scoped = _sidebar(client, "worker")

    assert scoped["errors"] == []
    assert scoped["recents"].get("retry") is not True
    assert [row["id"] for row in scoped["recents"]["sessions"]] == ["worker-chat"]

    aggregated = _sidebar(client, "all")

    assert aggregated["errors"] == []
    assert [row["id"] for row in aggregated["recents"]["sessions"]] == ["worker-chat"]


def test_heal_exhaustion_is_keyed_by_the_store_that_was_opened(profiles_on_disk):
    """The heal latch records the path ``_read_profile_db`` opened; asking about a profile must
    look up that same path, or the "heal exhausted" notice never fires on a migrated home."""
    from hermes_cli import web_server_sessions as sessions_mod
    from hermes_cli.web_routers import profiles as profiles_routes

    home = profiles_on_disk["worker"]
    store = _migrated_store(home)
    _seed_session(store, "worker-chat")

    assert not profiles_routes._profile_heal_exhausted(home)

    sessions_mod._session_db_heal_exhausted.add(str(store))

    assert profiles_routes._profile_heal_exhausted(home)