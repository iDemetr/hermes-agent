"""One flat id per placed artifact (TD-20).

The contract answers "where does this live?" in four tables with four different key shapes, so
a reader had to know WHICH table to ask, and the second-level tables returned a path it had
already spelled. This module projects those four tables into ONE registry keyed by a flat
entity name:

    Placement(entity="plugin_catalog", side="profile", kind="file",
              location="cache/plugin-catalog.json", purpose="...")

``entity`` is what a reader passes (:func:`hermes_constants.get_hermes_path`). It is a NAME,
never a path: no category, no directory, no hierarchy, because the location is exactly the
thing that moves. ``ENTITY_OVERRIDES`` covers a basename that is ambiguous (``sessions.json``
-> ``sessions_index``) or unhelpful (``.tick.lock`` -> ``tick_lock``).

``location`` is the only field a move edits, and it is category-relative. The registry is a
PROJECTION: it holds no second copy of a fact the four tables already state. Nothing here
writes or resolves a home; this is data plus :func:`placement` and the import-time check
:func:`placement_disagreements`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import hermes_home_layout as layout
import hermes_home_layout_deep as deep

# A flat name: lowercase segments joined by ``-``/``_``, optionally carrying the basename's
# dotted tail -- several segments, because ``gateway.lifecycle.json`` holds two dots.
ENTITY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)*$")

KIND_CATEGORY = "category"
KIND_SUBCATEGORY = "subcategory"
KIND_ENTRY = "entry"
KIND_FILE = "file"
KIND_SUBTREE = "subtree"
KIND_CONTAINER = "container"

# Entities whose derived name is ambiguous. Empty today and expected to stay that way: the id
# is the basename. Every override is a second name for one artifact -- prefer fixing the row.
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

    A file keeps its extension (``jobs.json``, ``.tick.lock`` -> ``tick.lock``); a directory has
    none. Not the path with separators replaced: that would encode the location in the key and
    make every move rename the key.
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
                    continue  # an alias row: one entity, one location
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

    Built once at import because the tables are module constants: production never edits one
    at runtime. A caller that does -- a test simulating a move -- calls this, and the next
    resolution follows the table. The two indexes rebuild with the registry.
    """
    global _PLACEMENTS, _BY_LOCATION, _BY_SOURCE
    _PLACEMENTS = _build()
    # Two secondary indexes over the same rows: the older resolvers are asked by a NAME or by
    # a category-relative LOCATION, never by the flat entity.
    _BY_LOCATION = {
        side: {row.location: row for row in table.values()}
        for side, table in _PLACEMENTS.items()
    }
    _BY_SOURCE = {}
    for side, table in _PLACEMENTS.items():
        by_source = {row.source: row for row in table.values() if row.source}
        for name, destination in layout.root_entries(side).items():
            if name not in by_source and destination in _BY_LOCATION[side]:
                by_source[name] = _BY_LOCATION[side][destination]
        _BY_SOURCE[side] = by_source


refresh()


def placement_by_source(name: str, *, side: str) -> Placement | None:
    """The ENTRY row whose home-root name is *name*, or ``None``.

    An entry's own name and its location differ exactly when the contract relocates it.
    """
    layout._require_side(side)
    return _BY_SOURCE[side].get(name)


def placement_by_location(
    location: str, *, side: str, kinds: tuple[str, ...] | None = None
) -> Placement | None:
    """The row placed at *location* on *side*, or ``None``.

    Locations are unique per side (``placement_disagreements`` reports the one that is not).
    *kinds* narrows the answer so a caller asking for a grouping cannot silently receive a file.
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

    With no *side* the entity is looked up across sides, and an entity on more than one side is
    an ambiguity, not a guess: it raises.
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


def placement_disagreements(
    page_entities: Mapping[str, Sequence[str]] | None = None,
) -> tuple[str, ...]:
    """Where the projection, or the published page, contradicts the contract.

    An entity outside ``ENTITY_PATTERN`` is not a name a reader can pass, two rows with one entity
    is one name for two artifacts, two rows with one location is two ids for one artifact. With
    *page_entities* the page must also render each declared entity exactly once and nothing else.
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
    if page_entities is not None:
        for side, table in _PLACEMENTS.items():
            rendered = list(page_entities.get(side, ()))
            for entity in sorted(set(rendered)):
                if rendered.count(entity) > 1:
                    problems.append(f"{side}: {entity!r} is rendered twice on the page")
            for entity in sorted(set(table) - set(rendered)):
                problems.append(f"{side}: {entity!r} is absent from the contract page")
            for entity in sorted(set(rendered) - set(table)):
                problems.append(f"{side}: {entity!r} is on the page but not declared")
    return tuple(problems)
