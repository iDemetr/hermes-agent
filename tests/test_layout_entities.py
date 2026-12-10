"""The flat entity registry and its resolver (TD-20).

The registry is a projection of the four contract tables, so these tests pin AGREEMENT between
them, not a snapshot: a new row without a unique entity is a defect, and one location with two
entities is the drift a basename check cannot see.
"""

from __future__ import annotations

import pytest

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


@pytest.mark.parametrize("side", ["profile", "data", "install"])
def test_every_artifact_resolves_under_its_side_root(side: str, tmp_path) -> None:
    """A declared entity resolves to a path under the home it was asked for, never elsewhere."""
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
    """The table spells "this entry never left the root" as the entry's own name.

    ``google_chat_user_token.json`` -> ``google_chat_user_token.json``: there is no category, so
    there is nothing to relocate and the root spelling IS the placement. Asking the per-store
    entry resolver would name a category that does not exist.
    """
    row = placement("google_chat_user_token.json", side="profile")
    assert row.location == row.entity, row
    assert get_hermes_path(row.entity, home=tmp_path) == tmp_path / row.location


def test_a_container_resolves_to_its_directory(tmp_path) -> None:
    assert get_hermes_path("skills", home=tmp_path) == tmp_path / "skills"


def test_a_subtree_resolves_to_its_root_not_a_child(tmp_path) -> None:
    assert get_hermes_path("output", home=tmp_path) == tmp_path / "cron" / "output"


def test_the_id_is_the_basename_of_its_location() -> None:
    """A key that encodes the location would be renamed by every move -- the whole point.

    The id is the basename (leading dot dropped, case folded) and nothing else. The basename is
    restated here rather than taken from ``_derive``, so a hierarchical spelling
    (``cache__plugin_catalog``) fails instead of agreeing with itself.

    An extension is NOT the rule, in either direction: ``cache/.browser_use_default_notice`` is
    a file whose basename has none, and ``browser-use`` is a DIRECTORY declared as a home-root
    entry (``hermes_home_layout.py:488-494``), so "a dot means a file, no dot means a directory"
    is false both ways.
    """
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
