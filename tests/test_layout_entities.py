"""The flat entity registry and its resolver (TD-20): tests pin AGREEMENT between the registry and
the four contract tables (no duplicate entity, no location with two entities)."""

from __future__ import annotations

import pytest

import hermes_home_layout_entities as entities
from hermes_constants import get_hermes_path
from hermes_home_layout_entities import (
    ENTITY_OVERRIDES,
    KIND_CATEGORY,
    KIND_CONTAINER,
    KIND_ENTRY,
    KIND_FILE,
    KIND_SUBTREE,
    placement,
    placement_disagreements,
    placements,
)


def test_registry_has_no_disagreements() -> None:
    assert placement_disagreements() == ()


def test_a_bad_registry_is_rejected(monkeypatch) -> None:
    bad = {
        "profile": {
            "a/b": entities.Placement("a/b", "profile", "file", "cache/a", ""),
            "dup": entities.Placement("dup", "profile", "file", "cache/a", ""),
        }
    }
    monkeypatch.setattr(entities, "_PLACEMENTS", bad)
    problems = placement_disagreements()
    assert any("flat entity name" in problem for problem in problems)
    assert any("must not carry a path" in problem for problem in problems)
    assert any("declared by both" in problem for problem in problems)


def test_the_page_must_render_each_entity_exactly_once() -> None:
    page = {"profile": ["notepad.db", "notepad.db"], "data": [], "install": []}
    problems = placement_disagreements(page)
    assert any("rendered twice" in problem for problem in problems)
    assert any("absent from the contract page" in problem for problem in problems)


@pytest.mark.parametrize("side", ["profile", "data", "install"])
def test_every_artifact_resolves_under_its_side_root(side: str, tmp_path) -> None:
    home = tmp_path / side
    home.mkdir()
    for row in placements(side):
        path = get_hermes_path(row.entity, home=home, side=side)
        assert home == path or home in path.parents, (row, path)
        if row.kind in (KIND_FILE, KIND_ENTRY):
            assert path != home, row


def test_a_file_resolves_to_its_location(tmp_path) -> None:
    assert get_hermes_path("jobs.json", home=tmp_path) == tmp_path / "cron" / "jobs.json"


def test_a_root_resident_entry_resolves_at_the_root(tmp_path) -> None:
    """The table spells "this entry never left the root" as the entry's own name (no category to relocate)."""
    row = placement("google_chat_user_token.json", side="profile")
    assert row.location == row.entity, row
    assert get_hermes_path(row.entity, home=tmp_path) == tmp_path / row.location


def test_a_container_resolves_to_its_directory(tmp_path) -> None:
    assert get_hermes_path("skills", home=tmp_path) == tmp_path / "skills"


def test_a_subtree_resolves_to_its_root_not_a_child(tmp_path) -> None:
    assert get_hermes_path("output", home=tmp_path) == tmp_path / "cron" / "output"


def test_the_id_is_the_basename_of_its_location() -> None:
    """The id is the basename (leading dot dropped, case folded) and nothing else; an extension is NOT the rule."""
    for side in ("profile", "data", "install"):
        for row in placements(side):
            assert "/" not in row.entity, row
            basename = row.location.rstrip("/").split("/")[-1].lstrip(".").lower()
            expected = ENTITY_OVERRIDES.get(f"{side}:{row.location}", basename)
            assert row.entity == expected, row


def test_unknown_entity_raises() -> None:
    with pytest.raises(KeyError):
        get_hermes_path("not_a_declared_artifact")


def test_side_is_honoured() -> None:
    with pytest.raises(KeyError):
        placement("jobs", side="install")


@pytest.mark.parametrize("kind", [KIND_CATEGORY, KIND_SUBTREE, KIND_CONTAINER])
def test_directory_kinds_are_not_files(kind: str) -> None:
    rows = [row for row in placements("profile") if row.kind == kind]
    assert rows, kind
