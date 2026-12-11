"""SessionDB stamps its own store's profile onto new session rows (#99222).

Every profile-tree ``state.db`` belongs to exactly one profile, so when a
creation path passes no ``profile_name`` the store derives its own owner
instead of persisting NULL. NULL rows minted after the one-shot #94724
legacy-owner backfill stayed NULL forever and vanished from profile-keyed
consumers (desktop sidebar scope matching, ``@session:<profile>/<id>`` deep
links). Stores outside the profile tree must NOT guess — they keep NULL.

The contract puts ``state.db`` in the ``state`` category, so ownership is
derived from ``<root>/profiles/<name>/state/state.db`` (and the pre-relocation
``<root>/profiles/<name>/state.db``), never by substituting ``default``: the
data root owns no profile, and a substituted owner made every legacy row of a
non-default profile answer ``not_found`` on resume.
"""

import sqlite3

import pytest

import hermes_state
from hermes_constants import profile_home_for_store, profile_name_for_home
from hermes_state import SessionDB
from hermes_state_local_migration import validate_legacy_row
from hermes_state_runtime import RuntimeStoreError


@pytest.fixture
def hermes_root(tmp_path, monkeypatch):
    root = tmp_path / "hermes"
    for profile in ("workprof", "default"):
        (root / "profiles" / profile / "state").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(root))
    # get_default_hermes_root memoizes on (native_home, env) — the env change
    # invalidates the memo by itself, but re-point DEFAULT_DB_PATH so any
    # default-constructed SessionDB in the module under test stays sandboxed.
    monkeypatch.setattr(hermes_state, "DEFAULT_DB_PATH", _default_store(root))
    return root


def _default_store(root):
    return root / "profiles" / "default" / "state" / "state.db"


def _profile_of(db_path, session_id):
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT profile_name FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


@pytest.mark.parametrize("rel", ("profiles/default/state/state.db", "profiles/default/state.db"))
def test_default_profile_store_stamps_default(hermes_root, rel):
    db_path = hermes_root / rel
    db = SessionDB(db_path=db_path)
    try:
        db.create_session("s_default", source="cli")
    finally:
        db.close()
    assert _profile_of(db_path, "s_default") == "default"


@pytest.mark.parametrize("rel", ("profiles/workprof/state/state.db", "profiles/workprof/state.db"))
def test_named_profile_store_stamps_own_name(hermes_root, rel):
    db_path = hermes_root / rel
    db = SessionDB(db_path=db_path)
    try:
        db.create_session("s_prof", source="desktop")
    finally:
        db.close()
    assert _profile_of(db_path, "s_prof") == "workprof"


@pytest.mark.parametrize("rel", ("state.db", "profiles/default/state/state.db", "profiles/workprof/state/state.db"))
def test_owner_is_derived_through_the_profile_layer(hermes_root, rel):
    """One source of truth for "which profile owns this store".

    The store asks the profile layer about the home the contract puts it in instead of
    re-deriving ``profiles/<name>`` from ``db_path``; the duplicated arithmetic is what missed
    the ``state`` category. Where the layer answers "no owner" — a store outside the tree, and
    the data root once the default profile lives under ``profiles/`` — nothing is invented.
    """
    db_path = hermes_root / rel
    db = SessionDB(db_path=db_path)
    try:
        assert db._own_profile_name() == profile_name_for_home(profile_home_for_store(db_path))
    finally:
        db.close()


def test_explicit_profile_name_wins(hermes_root):
    db = SessionDB(db_path=_default_store(hermes_root))
    try:
        db.create_session("s_explicit", source="cli", profile_name="llm-wiki")
    finally:
        db.close()
    assert _profile_of(_default_store(hermes_root), "s_explicit") == "llm-wiki"


def test_store_outside_profile_tree_never_guesses(hermes_root, tmp_path):
    db_path = tmp_path / "elsewhere" / "state.db"
    db_path.parent.mkdir()
    db = SessionDB(db_path=db_path)
    try:
        db.create_session("s_outside", source="cli")
    finally:
        db.close()
    assert _profile_of(db_path, "s_outside") is None


def test_migrated_store_adopts_legacy_row_stamped_with_its_own_profile(hermes_root):
    """Desktop's pre-authority chats are stamped with the profile that owns them.

    The row is already the store's history, so resume must adopt it. Deriving no owner for the
    ``state/`` layout and substituting ``default`` turned every such row of a non-default profile
    into ``not_found`` — the Desktop "resume failed" toast.
    """
    db_path = hermes_root / "profiles" / "workprof" / "state" / "state.db"
    db = SessionDB(db_path=db_path)
    try:
        db.create_session("s_legacy", source="desktop", profile_name="workprof")
        validate_legacy_row(db, db.get_session("s_legacy"))  # must not raise
    finally:
        db.close()


def test_legacy_row_stamped_with_a_foreign_profile_stays_refused(hermes_root):
    db_path = hermes_root / "profiles" / "workprof" / "state" / "state.db"
    db = SessionDB(db_path=db_path)
    try:
        db.create_session("s_foreign", source="desktop", profile_name="someone-else")
        with pytest.raises(RuntimeStoreError, match="not_found"):
            validate_legacy_row(db, db.get_session("s_foreign"))
    finally:
        db.close()


def test_compression_child_of_null_parent_is_stamped(hermes_root):
    db_path = _default_store(hermes_root)
    db = SessionDB(db_path=db_path)
    try:
        db.create_session("s_parent", source="cli")
        # Simulate a legacy pre-ownership parent row.
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE sessions SET profile_name = NULL WHERE id = ?", ("s_parent",)
        )
        conn.commit()
        conn.close()
        db.publish_compression_child(
            parent_session_id="s_parent",
            child_session_id="s_child",
            source="cli",
            messages=[{"role": "user", "content": "hi"}],
            require_compression_lease=False,
        )
    finally:
        db.close()
    assert _profile_of(db_path, "s_child") == "default"


def test_peer_self_heal_insert_is_stamped(hermes_root):
    db_path = _default_store(hermes_root)
    db = SessionDB(db_path=db_path)
    try:
        # No prior row: the #82616 self-heal INSERT creates it.
        db.record_gateway_session_peer(
            "s_selfheal",
            source="telegram",
            user_id="u1",
            session_key="k1",
            chat_id="c1",
        )
    finally:
        db.close()
    assert _profile_of(db_path, "s_selfheal") == "default"


def test_legacy_backfill_still_targets_only_null(hermes_root):
    """The one-shot #94724 backfill contract is unchanged: explicit owners are
    never overwritten, and new rows no longer regenerate its input."""
    db_path = _default_store(hermes_root)
    db = SessionDB(db_path=db_path)
    try:
        db.create_session("s_new", source="cli")
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE sessions SET profile_name = NULL WHERE id = 's_new'")
        conn.commit()
        conn.close()
        assert db.backfill_null_session_profiles("workprof") == 1
        assert db.backfill_null_session_profiles("workprof") == 0
    finally:
        db.close()
    assert _profile_of(db_path, "s_new") == "workprof"
