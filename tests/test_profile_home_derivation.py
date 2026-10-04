"""A profile home is never a store's own directory.

The layout contract moved ``state.db`` and ``auth.json`` under ``state/``, so a store's parent
directory is a CATEGORY, not a profile. A ``home=<store>.parent`` that survived the move resolves
one level too deep: the quarantine ``.bak``, the ``oauth_heal_clean`` mark and a whole default
home skeleton all landed a directory below where the contract puts them. The rule is pinned here
once, on the helper every such reader goes through, rather than on each call site that uses it.
"""
from pathlib import Path

from hermes_constants import profile_home_for_store


def test_store_under_a_category_resolves_to_the_profile_above_it():
    """A migrated store, ``<profile>/state/state.db``, names the profile — not ``state/``."""
    assert profile_home_for_store(
        Path("C:/h/profiles/creator") / "state" / "state.db"
    ) == Path("C:/h/profiles/creator")


def test_external_store_keeps_its_own_root():
    """``hermes sessions --db <other>``: the copy stays beside the database it copies."""
    assert profile_home_for_store(Path("C:/elsewhere/mine.db")) == Path("C:/elsewhere")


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
