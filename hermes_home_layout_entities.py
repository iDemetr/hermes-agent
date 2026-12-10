"""One flat id per placed artifact (TD-20).

The contract answers "where does this live?" in four tables with four different key shapes: a
category by name, a home-root entry by name (destination in the table), a subcategory by path, and
a second-level name by its own path. A reader therefore had to know WHICH table to ask, and the
second-level tables returned a path it had already spelled -- so a move was a reader sweep (P30),
and the two layers ended up describing one disk location twice (TD-24 vs TD-20).

This module projects those four tables into ONE registry keyed by a flat entity name:

    Placement(entity="plugin_catalog", side="profile", kind="file",
              location="cache/plugin-catalog.json", purpose="...")

``entity`` is what a reader passes (:func:`hermes_constants.get_hermes_path`). It is a NAME, never
a path: it carries no category, no directory and no hierarchy, because the location is exactly the
thing that moves. Deriving it from the basename is only the default -- ``ENTITY_OVERRIDES`` exists
for a basename that is ambiguous (``sessions.json`` -> ``sessions_index``, since ``sessions`` is a
category) or unhelpful (``.tick.lock`` -> ``tick_lock``).

``location`` is the only field a move edits, and it is category-relative. The registry is a
PROJECTION: it holds no second copy of a fact the four tables already state.

Nothing here writes and nothing resolves a home; this is data plus the lookup
:func:`placement` and the import-time agreement check :func:`placement_disagreements`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import hermes_home_layout as layout
import hermes_home_layout_deep as deep

# A flat name: lowercase segments joined by ``-``/``_``, optionally carrying the basename's
# dotted tail. The tail is NOT limited to one segment because the id is the basename and a
# basename may hold several dots (``gateway.lifecycle.json``, ``gateway.error.log``); counting
# dots would make the pattern a rule about file NAMES rather than about flatness.
ENTITY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)*$")

KIND_CATEGORY = "category"
KIND_SUBCATEGORY = "subcategory"
KIND_ENTRY = "entry"
KIND_FILE = "file"
KIND_SUBTREE = "subtree"
KIND_CONTAINER = "container"

# Entities whose derived name is genuinely ambiguous. Empty today and expected to stay that way:
# the id is the basename (``jobs.json``), so a file is recognisable by its extension and a
# directory has none. Every override here is a second name for one artifact -- prefer fixing the
# row over adding one.
ENTITY_OVERRIDES: dict[str, str] = {}


@dataclass(frozen=True)
class Placement:
    """One artifact a reader can ask for by name."""

    entity: str
    side: str
    kind: str
    location: str
    purpose: str
    source: str = ""  # the home-root entry NAME an `entry` row renames; empty otherwise


def _derive(location: str) -> str:
    """The default entity for *location*: its basename, leading dot dropped, nothing else.

    A file keeps its extension (``jobs.json``, ``.tick.lock`` -> ``tick.lock``), so the id says
    "file" the way a filesystem does; a directory has no extension (``skills``, ``models``).
    Deliberately NOT the path with separators replaced: that would encode the location in the key
    and make every move rename the key, which is the defect this table exists to remove.
    """
    name = location.rstrip("/").split("/")[-1]
    if name == "*":  # a container's location is "<category>/*"; the directory is the category
        name = location.split("/")[0]
    return name.lstrip(".").lower()


_BUILD_PROBLEMS: list[str] = []


def _build() -> dict[str, dict[str, Placement]]:
    registry: dict[str, dict[str, Placement]] = {}
    _BUILD_PROBLEMS.clear()
    for side in layout.sides():
        categories = layout.categories(side)
        subcategories = deep.subcategories(side)
        entries = layout.root_entries(side)
        deep_rows = deep.deep_entries(side)
        # A directory can be declared at level 0/1 AND again as a deep container ("skills" and
        # "skills/*"). ONE artifact = one id: the level-1 row keeps the id and takes the container
        # kind (the promise that its children are generated), and the deep row only feeds
        # `classify_deep` -- it does not project a second placement.
        level_one = {category.name for category in categories} | {
            destination for name, destination in entries.items()
            if "/" not in destination and not layout.is_category(side, name)
        }
        subcategory_locations = {subcategory.name for subcategory in subcategories}
        containers = {row.path[:-2] for row in deep_rows
                      if row.path.endswith("/*") and row.path[:-2] in level_one}

        rows: list[tuple[str, str, str, str]] = []  # (kind, location, purpose, source)
        for category in categories:
            kind = KIND_CONTAINER if category.name in containers else KIND_CATEGORY
            rows.append((kind, category.name, category.purpose, category.name))
        for subcategory in subcategories:
            rows.append((KIND_SUBCATEGORY, subcategory.name, subcategory.purpose, subcategory.name))
        for name, destination in entries.items():
            # A row whose NAME is a category is that category's own placement, and a row whose
            # DESTINATION is a declared grouping is that grouping's member list -- neither is a
            # second artifact.
            if layout.is_category(side, name) or destination in subcategory_locations:
                continue
            rows.append((KIND_ENTRY, destination, f"The home-root entry {name!r}.", name))
        for entry in deep_rows:
            if entry.path.endswith("/*"):
                if entry.path[:-2] in level_one:
                    continue
                kind = KIND_CONTAINER
            elif entry.kind == deep.DEEP_FILE:
                kind = KIND_FILE
            else:
                kind = KIND_SUBTREE
            rows.append((kind, entry.path, entry.purpose, entry.path))

        table: dict[str, Placement] = {}
        for kind, location, purpose, source in rows:
            entity = ENTITY_OVERRIDES.get(f"{side}:{location}") or _derive(location)
            existing = table.get(entity)
            if existing is not None:
                if existing.location == location:
                    continue  # an alias row for the same place: one entity, one location
                # Kept as the FIRST row so the module still imports and the resolver works; the
                # disagreement is reported, never silently resolved.
                _BUILD_PROBLEMS.append(
                    f"{side}: entity {entity!r} is claimed by two locations "
                    f"({existing.location!r} and {location!r})"
                )
                continue
            table[entity] = Placement(entity, side, kind, location, purpose, source)
        registry[side] = table
    return registry


_PLACEMENTS: dict[str, dict[str, Placement]]
_BY_LOCATION: dict[str, dict[str, Placement]]
_BY_SOURCE: dict[str, dict[str, Placement]]


def refresh() -> None:
    """Rebuild the projection from the CURRENT contract tables.

    Built once at import because the tables are module constants: production never edits one at
    runtime. A caller that does -- a test simulating a move, which is how "a rename is a table
    edit and zero reader edits" gets proved -- calls this, and the next resolution follows the
    table. The two indexes rebuild with the registry, so a name and a location never disagree
    with each other halfway through a change.
    """
    global _PLACEMENTS, _BY_LOCATION, _BY_SOURCE
    _PLACEMENTS = _build()
    # Two secondary indexes over the same rows, because the four older resolvers are asked by a
    # NAME (``logs``, an entry's own name) or by a category-relative LOCATION (``cache/models``,
    # a deep path), never by the flat entity. They exist so those resolvers take their facts from
    # THIS registry instead of re-reading the tables -- one registry, or the layers drift again.
    _BY_LOCATION = {
        side: {row.location: row for row in table.values()}
        for side, table in _PLACEMENTS.items()
    }
    _BY_SOURCE = {}
    for side, table in _PLACEMENTS.items():
        by_source = {row.source: row for row in table.values() if row.source}
        # An entry row that does not project its own placement is an ALIAS: a name that is a
        # category's own placement, or an entry whose destination is a published grouping
        # (``checkpoints`` -> ``backups/checkpoints``). The older resolvers are asked by that
        # NAME, so the index has to answer with the artifact the name points at instead of
        # leaving the caller to fall through to "not declared".
        for name, destination in layout.root_entries(side).items():
            if name not in by_source and destination in _BY_LOCATION[side]:
                by_source[name] = _BY_LOCATION[side][destination]
        _BY_SOURCE[side] = by_source


refresh()


def placement_by_source(name: str, *, side: str) -> Placement | None:
    """The ENTRY row whose home-root name is *name*, or ``None``.

    An entry's own name and its location differ exactly when the contract relocates it, which is
    the question ``get_hermes_home_path``'s caller already answered by passing a category: the row
    confirms the name under that category instead of a second table lookup doing it.
    """
    layout._require_side(side)
    return _BY_SOURCE[side].get(name)


def placement_by_location(
    location: str, *, side: str, kinds: tuple[str, ...] | None = None
) -> Placement | None:
    """The row placed at *location* on *side*, or ``None``.

    Locations are unique per side (``placement_disagreements`` reports the one row that is not),
    so a location is as good a handle as an entity for a caller that only has a path -- a deep
    name (``cron/output``) or a published grouping (``cache/models``). *kinds* narrows the answer
    so a caller asking for a grouping cannot silently receive a file that happens to sit there.
    """
    layout._require_side(side)
    row = _BY_LOCATION[side].get(location.strip("/"))
    if row is None or (kinds is not None and row.kind not in kinds):
        return None
    return row



def placements(side: str) -> tuple[Placement, ...]:
    """Every placed artifact of *side*, in registration order."""
    layout._require_side(side)
    return tuple(_PLACEMENTS[side].values())


def placement(entity: str, *, side: str | None = None) -> Placement:
    """The row named *entity*, or ``KeyError``.

    With no *side* the entity is looked up across sides, and an entity that exists on more than
    one side is an ambiguity, not a guess: it raises, because a reader that did not say which
    root it means is exactly the drift the resolver exists to expose.
    """
    if side is not None:
        layout._require_side(side)
        row = _PLACEMENTS[side].get(entity)
        if row is None:
            raise KeyError(f"{entity!r} is not a declared artifact of the {side} home")
        return row
    found = [table[entity] for table in _PLACEMENTS.values() if entity in table]
    if not found:
        raise KeyError(f"{entity!r} is not a declared artifact; declare it in the contract tables")
    if len(found) > 1:
        sides = ", ".join(row.side for row in found)
        raise KeyError(f"{entity!r} exists on several sides ({sides}); pass side=")
    return found[0]


def placement_disagreements() -> tuple[str, ...]:
    """Where the projection contradicts itself or its source tables.

    Read by the contract validator and by the rule that guards a new row. An entity that is not
    ``ENTITY_PATTERN`` (a lowercase head plus lowercase dot-separated segments) is not a name a
    reader can pass; two rows with one entity is one name for two artifacts; two rows with one
    location is two ids for one artifact (the drift a basename check cannot see). All three
    render a page and pass a validator until something asks.
    """
    problems: list[str] = list(_BUILD_PROBLEMS)
    for side, table in _PLACEMENTS.items():
        seen_location: dict[str, str] = {}
        for entity, row in table.items():
            if not ENTITY_PATTERN.match(entity):
                problems.append(f"{side}: {entity!r} is not a flat entity name")
            if "/" in entity:
                problems.append(f"{side}: {entity!r} must not carry a path")
            if row.location in seen_location:
                problems.append(
                    f"{side}: {row.location!r} is declared by both {seen_location[row.location]!r} "
                    f"and {entity!r}"
                )
            seen_location[row.location] = entity
    return tuple(problems)
