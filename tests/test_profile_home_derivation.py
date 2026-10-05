"""A profile home is never a store's own directory.

The layout contract moved ``state.db`` and ``auth.json`` under ``state/``, so a store's parent
directory is a CATEGORY, not a profile. A ``home=<store>.parent`` that survived the move resolves
one level too deep: the quarantine ``.bak``, the ``oauth_heal_clean`` mark and a whole default
home skeleton all landed a directory below where the contract puts them. The rule is pinned here
once, on the helper every such reader goes through, rather than on each call site that uses it.

The SILENT half is the expensive one and is tested here as behaviour, not as call-site shape:
``load_config_readonly()`` against ``<profile>/state/config.yaml`` finds no file and returns
``DEFAULT_CONFIG``, so ``sessions.show_subagents`` read as ABSENT on every migrated profile and
the lists quietly dropped delegate runs. ``hermes_cli.session_listing`` is the shared sink of
those readers; it no longer scaffolds such a path and logs the refusal, but it still answers with
the default value rather than raising — that remaining gap is pinned by an xfail below.
"""
from pathlib import Path

import pytest

import hermes_home_layout as home_layout
from hermes_constants import profile_home_for_store


def test_store_under_a_category_resolves_to_the_profile_above_it():
    """A migrated store, ``<profile>/state/state.db``, names the profile — not ``state/``."""
    assert profile_home_for_store(
        Path("C:/h/profiles/creator") / "state" / "state.db"
    ) == Path("C:/h/profiles/creator")


def test_external_store_keeps_its_own_root():
    """``hermes sessions --db <other>``: the copy stays beside the database it copies."""
    assert profile_home_for_store(Path("C:/elsewhere/mine.db")) == Path("C:/elsewhere")


def test_a_store_under_an_undeclared_directory_comes_back_unchanged(tmp_path):
    """The no-op half, on real paths: a directory the contract declares as no category is
    already a home, so the helper must not strip a level off it."""
    home = tmp_path / "scratch"
    (home / "not_a_category").mkdir(parents=True)
    store = home / "not_a_category" / "mine.db"
    store.write_bytes(b"")

    assert store.parent.name not in home_layout.category_names(home_layout.PROFILE)
    assert profile_home_for_store(store) == store.parent


def test_one_profile_serves_both_store_shapes(tmp_path):
    """BOTH shapes of the same home's store resolve to the same profile.

    The point of the helper is that a reader cannot tell which shape it was handed: a migrated
    ``<home>/state/state.db`` and an unmigrated ``<home>/state.db`` are the same profile, so the
    config that governs one governs the other. Asserted against real paths on disk — the synthetic
    HOME carries both files at once.
    """
    home = tmp_path / "profiles" / "creator"
    (home / "state").mkdir(parents=True)
    (home / "state" / "state.db").write_bytes(b"")
    (home / "state.db").write_bytes(b"")

    assert profile_home_for_store(home / "state" / "state.db") == home
    assert profile_home_for_store(home / "state.db") == home


def _profile_with_show_subagents(home: Path, *, show: bool) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text(
        f"sessions:\n  show_subagents: {str(show).lower()}\n", encoding="utf-8")
    return home


def test_a_migrated_store_parent_reads_a_default_not_the_profiles_setting(tmp_path):
    """The silent half of the regression: the category directory holds no config at all.

    Reproduced through the exact read the buggy ``<store>.parent`` performed — override HOME to
    the category path, read the config, look up the setting. The answer is ``DEFAULT_CONFIG``'s,
    i.e. ABSENT, on a profile that turned the setting ON, with no error anywhere. The sink's own
    refusal (below) is what stops a future caller from getting here.
    """
    from hermes_cli.config import load_config_readonly
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    home = _profile_with_show_subagents(tmp_path / "creator", show=True)
    (home / "state").mkdir()
    (home / "state" / "state.db").write_bytes(b"")
    assert not (home / "state" / "config.yaml").exists(), (
        "the premise of the regression: nothing at the category path means a DEFAULT, not a miss")

    token = set_hermes_home_override(str((home / "state" / "state.db").parent))
    try:
        category_read = load_config_readonly().get("sessions") or {}
    finally:
        reset_hermes_home_override(token)
    token = set_hermes_home_override(str(home))
    try:
        profile_read = load_config_readonly().get("sessions") or {}
    finally:
        reset_hermes_home_override(token)

    # The default is not "absent" but an explicit False, which is worse: a profile that turned
    # the setting ON was rendered as one that never did.
    assert not category_read.get("show_subagents")
    assert profile_read.get("show_subagents") is True


def test_the_store_home_helper_reads_the_profiles_own_setting(tmp_path):
    """Same profile, same store, read through the helper: the declared setting is honoured."""
    from hermes_cli.session_listing import show_subagent_sessions

    home = _profile_with_show_subagents(tmp_path / "creator", show=True)
    (home / "state").mkdir()
    (home / "state" / "state.db").write_bytes(b"")

    assert show_subagent_sessions(profile_home_for_store(home / "state" / "state.db")) is True


@pytest.mark.parametrize("entry", ["show_subagent_sessions", "subagent_listing_scope"])
def test_a_category_named_home_never_yields_the_profiles_declared_setting(tmp_path, entry):
    """The safety half of the rule, on both sink entry points.

    Handed a category directory the sink cannot reach the profile's own ``config.yaml``, so the
    only answer it can produce is the default one. What must never happen is the opposite
    failure — a category path reporting the profile's declared setting, which would render one
    profile's knob as another's. This pins the direction that is guaranteed rather than the
    absence of a crash.

    ``subagent_listing_scope`` is pinned separately from ``show_subagent_sessions`` because it
    has an early return for source-scoped slices that never reaches the inner read.
    """
    from hermes_cli import session_listing

    profile = _profile_with_show_subagents(tmp_path / "profiles" / "creator", show=True)
    category_home = profile / "state"
    category_home.mkdir()
    (category_home / "state.db").write_bytes(b"")
    result = getattr(session_listing, entry)(category_home)

    enabled = result if entry == "show_subagent_sessions" else result[0]
    assert enabled is not True, "a category path must not report the profile's own setting"


@pytest.mark.parametrize("entry", ["show_subagent_sessions", "subagent_listing_scope"])
def test_a_category_named_home_is_reported_rather_than_scaffolded(tmp_path, caplog, entry):
    """The refusal is real but it is a logged one: no home is materialised inside the category,
    and the reason names the path. Asserted on the record, not on a return value."""
    from hermes_cli import session_listing

    profile = _profile_with_show_subagents(tmp_path / "profiles" / "creator", show=True)
    category_home = profile / "state"
    category_home.mkdir()
    (category_home / "state.db").write_bytes(b"")

    with caplog.at_level("ERROR", logger="hermes_cli.config"):
        getattr(session_listing, entry)(category_home)

    assert [p.name for p in category_home.iterdir()] == ["state.db"], (
        "the category directory must not be scaffolded into a home")
    refusals = [r for r in caplog.records if "category path mistaken for a profile home" in r.getMessage()]
    assert len(refusals) == 1, f"expected exactly one refusal naming the path, got {caplog.records}"
    assert str(category_home) in refusals[0].getMessage()


@pytest.mark.xfail(
    strict=True,
    reason="GAP: the sink logs the refusal but still RETURNS DEFAULT_CONFIG's value instead of "
           "raising, so a category-named home is only loud in the log. Implement the hard "
           "refusal (raise ValueError naming the category path) and delete this marker.",
)
@pytest.mark.parametrize("entry", ["show_subagent_sessions", "subagent_listing_scope"])
def test_a_category_named_home_is_refused_outright(tmp_path, entry):
    """The loud half, stated as its own test so the gap above cannot be forgotten.

    Both entry points currently answer a category directory with the default value and an ERROR
    record; nothing raises. Callers cannot tell that answer from an honest ``show_subagents: false``
    on a profile that never enabled it.
    """
    from hermes_cli import session_listing

    profile = _profile_with_show_subagents(tmp_path / "profiles" / "creator", show=True)
    category_home = profile / "state"
    category_home.mkdir()

    with pytest.raises(ValueError, match="profile-category directory"):
        getattr(session_listing, entry)(category_home)


def test_the_sink_still_serves_a_home_whose_name_is_a_category(tmp_path):
    """The refusal is about a profile's CATEGORY, not about spelling: a genuine home named after
    a category (a custom ``HERMES_HOME`` called ``home``, or a profile the user named ``skills``)
    keeps working — its parent is a data directory, not a profile home."""
    from hermes_cli.session_listing import show_subagent_sessions

    home = _profile_with_show_subagents(tmp_path / "custom-root" / "home", show=True)
    assert show_subagent_sessions(home) is True


def test_the_sink_still_serves_an_ordinary_profile_home(tmp_path):
    """The common case, unrefused: the guard only fires on the category-under-a-profile shape."""
    from hermes_cli.session_listing import show_subagent_sessions

    home = _profile_with_show_subagents(tmp_path / "profiles" / "creator", show=True)
    assert show_subagent_sessions(home) is True


def test_category_named_home_is_never_scaffolded(tmp_path, monkeypatch):
    """A home named after a declared category is refused, not scaffolded.

    Scaffolding it is what materialised a second, default-shaped home inside ``creator/state``.
    The ensure memo is per-path, so that happened once and then read as healthy for the life of
    the process — the damage is invisible precisely because it is memoised.
    """
    from hermes_cli import config as config_mod

    category_named_home = tmp_path / "state"
    category_named_home.mkdir()
    monkeypatch.setattr(config_mod, "get_hermes_home", lambda: category_named_home)
    monkeypatch.setattr(config_mod, "_HERMES_HOME_ENSURED", set())

    config_mod.ensure_hermes_home()

    assert list(category_named_home.iterdir()) == []
