"""TD-21: a category and a subgroup resolve by NAME, and a move is a table edit.

The property that matters is not "the path is right today" but "the reader asked the table":
the relocation case below edits the contract and asserts the same call follows it, with no
reader change. That is the resolution question P30 separates from declaration.
"""

from __future__ import annotations

import pytest

import hermes_home_layout as layout
import hermes_home_layout_entities as entities
from hermes_constants import (
    get_hermes_category_path,
    get_hermes_dir,
    get_hermes_subcategory_path,
)


@pytest.fixture
def contract_edit():
    """A simulated contract edit must not outlive its test: the projection is cached at import."""
    yield
    entities.refresh()


# --- category -------------------------------------------------------------


def test_category_resolves_at_its_own_name(tmp_path):
    assert get_hermes_category_path("logs", home=tmp_path) == tmp_path / "logs"


@pytest.mark.parametrize("name", ["config.yaml", "not-a-category", "bin", "profiles"])
def test_undeclared_or_other_side_name_is_a_keyerror(tmp_path, name):
    with pytest.raises(KeyError):
        get_hermes_category_path(name, home=tmp_path)


def test_relocated_category_follows_the_table(tmp_path, monkeypatch, contract_edit):
    """Delete the Category row, add a placement row: the SAME call must follow it."""
    monkeypatch.setattr(
        layout,
        "_CATEGORIES",
        {**layout._CATEGORIES,
         layout.PROFILE: tuple(c for c in layout._CATEGORIES[layout.PROFILE] if c.name != "logs")},
    )
    monkeypatch.setitem(layout._ROOT_ENTRIES[layout.PROFILE], "logs", "diagnostics/logs")
    entities.refresh()

    assert get_hermes_category_path("logs", home=tmp_path) == tmp_path / "diagnostics" / "logs"

    # A home the migration has not reached keeps serving the directory it has.
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "agent.log").write_text("x", encoding="utf-8")
    assert get_hermes_category_path("logs", home=tmp_path) == tmp_path / "logs"


def test_empty_legacy_category_does_not_shadow_the_destination(tmp_path, monkeypatch, contract_edit):
    monkeypatch.setattr(
        layout,
        "_CATEGORIES",
        {**layout._CATEGORIES,
         layout.PROFILE: tuple(c for c in layout._CATEGORIES[layout.PROFILE] if c.name != "logs")},
    )
    monkeypatch.setitem(layout._ROOT_ENTRIES[layout.PROFILE], "logs", "diagnostics/logs")
    entities.refresh()
    (tmp_path / "logs").mkdir()
    assert get_hermes_category_path("logs", home=tmp_path) == tmp_path / "diagnostics" / "logs"


# --- subgroup -------------------------------------------------------------


def test_subcategory_resolves_by_its_published_name(tmp_path):
    assert get_hermes_subcategory_path("cache/models", home=tmp_path) == tmp_path / "cache" / "models"


@pytest.mark.parametrize("name", ["cache", "cache/not-declared", "backups/checkpoints/extra"])
def test_undeclared_subcategory_is_a_keyerror(tmp_path, name):
    with pytest.raises(KeyError):
        get_hermes_subcategory_path(name, home=tmp_path)


# --- the legacy pair is judged by the table -------------------------------


def test_legacy_pair_serves_a_populated_root_copy(tmp_path):
    (tmp_path / "image_cache").mkdir()
    (tmp_path / "image_cache" / "a.png").write_bytes(b"x")
    assert get_hermes_dir("cache/images", "image_cache", home=tmp_path) == tmp_path / "image_cache"


def test_legacy_pair_resolves_the_canonical_path_on_a_fresh_home(tmp_path):
    assert get_hermes_dir("cache/images", "image_cache", home=tmp_path) == tmp_path / "cache" / "images"


def test_pair_the_table_does_not_hold_raises(tmp_path):
    """The pair is a claim; the table is the authority. A typo must not serve a path
    nothing migrates."""
    with pytest.raises(KeyError):
        get_hermes_dir("cache/imags", "image_cache", home=tmp_path)
    with pytest.raises(KeyError):
        get_hermes_dir("cache/images", "image_cache_typo", home=tmp_path)
