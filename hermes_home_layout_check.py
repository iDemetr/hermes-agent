"""Walk a real Hermes home and report every home-root entry the contract does not account for.

:func:`check_home` is the entry point, and it takes the home as an argument so it is testable
against a temp directory; ``scripts/check_home_layout.py`` resolves the real one and turns the
report into an exit status. The nine buckets and their glosses are listed in ``_SECTIONS``;
only ``misplaced``, ``undeclared``, ``duplicates`` and ``shadows`` are a failure.

The caller's rule: this module reads and never writes, and it never resolves a link out of
the home -- a symlink or junction is judged by NAME, because ``lsp`` and ``pets`` in a real
profile are junctions into a shared tree, and listing one would classify the target's
contents rather than this home's layout.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import hermes_home_layout as layout
import hermes_home_layout_deep as deep
# An EMPTY legacy directory deliberately does not count as populated: install scaffolding
# creates bare stubs, and honouring one would shadow the canonical path (#27602).
from hermes_constants import _legacy_path_has_content, get_hermes_category_path
from hermes_home_layout_safety import CONFLICT_JOURNAL_NAME
from pm.filesystem import is_junction

_SECTIONS: tuple[tuple[str, str], ...] = (
    ("misplaced", "a name the contract knows, in the wrong place"),
    ("undeclared", "a name no table accounts for"),
    ("duplicates", "a relocation whose root copy and destination are BOTH populated"),
    ("shadows", "a declared name under a category it does not belong to"),
    ("markers", "declared: written at the root to be read, read back by no code"),
    ("conflicts", "a protected collision the migration refused to merge, still frozen"),
    ("retired", "a path the operator retired; present by decision"),
    ("unmanaged", "the operator's own files; never a failure"),
    ("legacy", "a populated legacy path; the migration retires it"),
)

_MISPLACED_WHY: dict[str, str] = {
    "relocated": "belongs at {belongs}",
    "derived": "belongs under category {belongs}",
    "not-a-directory": "is a declared category, but not a directory",
}


@dataclass(frozen=True)
class Misplaced:
    """A home-root entry the contract knows and that is in the wrong place.

    ``grouping`` is the declared second-level grouping of the destination, or ``""``.
    """

    name: str
    reason: str
    belongs: str
    grouping: str = ""


@dataclass(frozen=True)
class Legacy:
    """A ``LEGACY_ALIASES`` path that still exists and still has content in it."""

    name: str
    canonical: str


@dataclass(frozen=True)
class Duplicate:
    """A declared relocation whose root copy and destination are both populated.

    ``serves`` is the path a reader gets today, not the one the contract wants.
    """

    name: str
    destination: str
    serves: str


@dataclass(frozen=True)
class Shadow:
    """A depth-2 entry reusing a declared name somewhere that name does not belong."""

    path: str
    declared_by: str


@dataclass(frozen=True)
class Retired:
    """A ``RETIRED_LAYOUT_PATHS`` row the home actually carries."""

    path: str
    reason: str


@dataclass(frozen=True)
class Report:
    """What one check of one home found, in every bucket, sorted for stable diffs between runs."""

    side: str
    home: Path
    home_exists: bool
    misplaced: tuple[Misplaced, ...] = ()
    undeclared: tuple[str, ...] = ()
    duplicates: tuple[Duplicate, ...] = ()
    shadows: tuple[Shadow, ...] = ()
    markers: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    retired: tuple[Retired, ...] = ()
    unmanaged: tuple[str, ...] = ()
    legacy: tuple[Legacy, ...] = ()

    @property
    def is_failure(self) -> bool:
        """Whether this home needs work: something misplaced, undeclared, duplicated or shadowed.

        The other buckets are receipts, reasons, decisions or the operator's own files;
        failing on them would make the count a lie.
        """
        return bool(self.misplaced or self.undeclared or self.duplicates or self.shadows)

    def as_dict(self) -> dict:
        return {
            "side": self.side,
            "home": str(self.home),
            "home_exists": self.home_exists,
            "is_failure": self.is_failure,
            "misplaced": [
                {
                    "name": entry.name,
                    "reason": entry.reason,
                    "belongs": entry.belongs,
                    "grouping": entry.grouping,
                }
                for entry in self.misplaced
            ],
            "undeclared": list(self.undeclared),
            "duplicates": [
                {
                    "name": entry.name,
                    "destination": entry.destination,
                    "serves": entry.serves,
                }
                for entry in self.duplicates
            ],
            "shadows": [
                {"path": entry.path, "declared_by": entry.declared_by} for entry in self.shadows
            ],
            "markers": list(self.markers),
            "conflicts": list(self.conflicts),
            "retired": [{"path": entry.path, "reason": entry.reason} for entry in self.retired],
            "unmanaged": list(self.unmanaged),
            "legacy": [{"name": entry.name, "canonical": entry.canonical} for entry in self.legacy],
        }

    def render(self) -> str:
        """The report as text for a person: every bucket, always, in a fixed shape."""
        lines = [
            "Hermes home layout check",
            f"  home: {self.home}",
            f"  side: {self.side}",
        ]
        if not self.home_exists:
            lines += ["", f"no {self.side} home directory at this path; nothing to check"]
        else:
            for name, gloss in _SECTIONS:
                rows = _rows(self, name)
                lines += ["", f"{name} ({len(rows)}) - {gloss}"]
                _append_rows(lines, rows)
        lines.append("")
        lines.append(self._verdict())
        return "\n".join(lines) + "\n"

    def _verdict(self) -> str:
        if not self.home_exists:
            return "OK: nothing to report"
        if self.is_failure:
            return (
                f"FAIL: {len(self.misplaced)} misplaced, {len(self.undeclared)} undeclared, "
                f"{len(self.duplicates)} duplicate, {len(self.shadows)} shadow"
            )
        return "OK: no misplaced, undeclared, duplicate or shadowed entry"


def check_home(side: str, home: Path) -> Report:
    """Check the home-root entries of *home* against the contract for *side*.

    A home that does not exist is not an error: a fresh install legitimately has no profile
    yet. Every side goes through the same table-driven buckets below the guard.
    """
    if side not in layout.sides():
        raise ValueError(f"Unknown Hermes home side {side!r}; expected one of {', '.join(layout.sides())}.")
    home = Path(home)
    if not home.is_dir():
        return Report(side=side, home=home, home_exists=False)

    entries = sorted(home.iterdir(), key=lambda entry: entry.name)
    names = [entry.name for entry in entries]
    duplicates, shadows, retired = _retire(
        side, _duplicates(side, home), _shadows(side, entries)
    )
    return Report(
        side=side,
        home=home,
        home_exists=True,
        misplaced=_misplaced(side, entries),
        undeclared=_undeclared(side, names),
        duplicates=duplicates,
        shadows=shadows,
        markers=tuple(sorted(name for name in names if layout.is_marker(side, name))),
        conflicts=_conflicts(home),
        retired=retired,
        unmanaged=tuple(sorted(layout.unmanaged_entries(side, names))),
        legacy=_legacy(home, names),
    )


def _misplaced(side: str, entries: Sequence[Path]) -> tuple[Misplaced, ...]:
    """Home-root entries the contract knows and that are not where it puts them."""
    categories = set(layout.category_names(side))
    placements = layout.root_entries(side)
    found: list[Misplaced] = []
    for entry in entries:
        name = entry.name
        if name in categories:
            if not _is_directory(entry):
                found.append(Misplaced(name, "not-a-directory", name))
            continue
        target = placements.get(name)
        if target is not None and target != name:
            found.append(Misplaced(name, "relocated", target, _grouping(side, name)))
            continue
        derived = layout.classify_derived(side, name)
        if derived is not None and derived[0] is not None:
            # A SQLite ``-wal``/``-shm`` carries category None: it belongs beside its base.
            found.append(Misplaced(name, "derived", derived[0], _grouping(side, name)))
    return tuple(sorted(found, key=lambda entry: entry.name))


def _grouping(side: str, name: str) -> str:
    """The declared second-level grouping *name* belongs under, or ``""``.

    From the subcategory table, never parsed off the destination string.
    """
    subcategory = deep.classify_subcategory(side, name)
    return subcategory.name if subcategory is not None else ""


def _undeclared(side: str, names: Sequence[str]) -> tuple[str, ...]:
    """Home-root entries no table accounts for.

    Legacy alias heads are excluded: they belong in ``legacy``, which knows the emptiness rule.
    """
    legacy_heads = {alias.split("/", 1)[0] for alias, _ in layout.LEGACY_ALIASES}
    candidates = [name for name in names if name not in legacy_heads]
    return tuple(sorted(layout.undeclared_entries(side, candidates)))


def _duplicates(side: str, home: Path) -> tuple[Duplicate, ...]:
    """Declared relocations whose root copy AND destination are both populated.

    Both sides use the resolver's emptiness rule, so a bare destination directory is not a copy.
    """
    found: list[Duplicate] = []
    for name, destination in sorted(layout.root_entries(side).items()):
        if destination == name:
            continue
        root_populated = _legacy_path_has_content(home / name)
        if not root_populated or not _legacy_path_has_content(home / destination):
            continue
        # ``_contract_home_path`` serves the root copy while it is populated.
        serves = name if root_populated else destination
        found.append(Duplicate(name, destination, serves))
    return tuple(found)


def _shadows(side: str, entries: Sequence[Path]) -> tuple[Shadow, ...]:
    """Depth-2 entries that reuse a declared name while not being where it belongs.

    One level down, not a tree walk: only a real-directory category is listed, links are never
    followed, and only a child whose name another row already owns is reported.
    """
    names, placed, owned = _shadow_sets()
    categories = set(layout.category_names(side))
    found: list[Shadow] = []
    for entry in entries:
        if entry.name not in categories or entry.name in owned or not _descendable(entry):
            continue
        try:
            children = [child.name for child in entry.iterdir()]
        except OSError:  # a category nobody can list is not a shadow finding
            continue
        for child in children:
            path = f"{entry.name}/{child}"
            if child in names and path not in placed:
                found.append(Shadow(path, child))
    return tuple(sorted(found, key=lambda shadow: shadow.path))


def _shadow_sets() -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """``(names that can shadow, paths that are PLACED, categories owned wholesale)``.

    From both sides of the contract: ``state/bot_relay`` reuses a DATA-side name in a profile.
    """
    names: set[str] = set()
    placed: set[str] = set()
    owned: set[str] = set()
    for side in layout.sides():
        names.update(layout.root_entries(side))
        names.update(layout.category_names(side))
        placed.update(layout.root_entries(side).values())
        placed.update(layout.category_names(side))
    for side in layout.sides():
        for row in deep.deep_entries(side):
            path = row.path.strip("/")
            if path.endswith("/*"):
                owned.add(path[:-2])
                continue
            placed.add(path)
            names.add(path.rsplit("/", 1)[-1])
        placed.update(sub.name for sub in deep.subcategories(side))
    return frozenset(names), frozenset(placed), frozenset(owned)


def _descendable(entry: Path) -> bool:
    """Whether *entry* is a real directory this check may list (never a link, never a file)."""
    return not entry.is_symlink() and not _is_junction(entry) and entry.is_dir()


def _retire(
    side: str, duplicates: Sequence[Duplicate], shadows: Sequence[Shadow]
) -> tuple[tuple[Duplicate, ...], tuple[Shadow, ...], tuple[Retired, ...]]:
    """``(live duplicates, live shadows, retired)``: a retired path stops being a failure.

    It is still printed, because "the operator knows" and "nobody can see it" differ.
    """
    rows = {row.path: row for row in layout.retired_paths(side)}
    live_duplicates = tuple(entry for entry in duplicates if entry.name not in rows)
    live_shadows = tuple(entry for entry in shadows if entry.path not in rows)
    retired = tuple(
        Retired(path, rows[path].reason)
        for path in sorted({entry.name for entry in duplicates} | {entry.path for entry in shadows})
        if path in rows
    )
    return live_duplicates, live_shadows, retired


def _conflicts(home: Path) -> tuple[str, ...]:
    """The frozen refusals in the conflict journal, or nothing.

    A missing or corrupt journal is silence, not a failure.
    """
    try:
        payload = json.loads((get_hermes_category_path("logs", home=home) / CONFLICT_JOURNAL_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    entries = payload.get("conflicts") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return ()
    return tuple(sorted(str(entry) for entry in entries))


def _legacy(home: Path, names: Sequence[str]) -> tuple[Legacy, ...]:
    """Populated ``LEGACY_ALIASES`` paths present under *home*, sorted.

    The alias table is global, so a data root carries one too; a listing yields the alias head.
    """
    by_head: dict[str, list[tuple[str, str]]] = {}
    for alias, canonical in layout.LEGACY_ALIASES:
        by_head.setdefault(alias.split("/", 1)[0], []).append((alias, canonical))
    found: list[Legacy] = []
    for head in names:
        for alias, canonical in by_head.get(head, ()):
            if _legacy_path_has_content(home / alias):
                found.append(Legacy(alias, canonical))
    return tuple(sorted(found, key=lambda entry: entry.name))


def _is_directory(entry: Path) -> bool:
    """Whether *entry* is a directory for the contract's purposes.

    A symlink or junction counts WITHOUT being resolved: ``lsp`` and ``pets`` are junctions
    into a shared tree, and following one would judge another profile's tree against this home.
    """
    if entry.is_symlink() or _is_junction(entry):
        return True
    return entry.is_dir()


def _is_junction(entry: Path | os.DirEntry) -> bool:
    """True when *entry* is a Windows junction (a mount-point reparse point).

    ``is_junction`` exists on a ``Path``/``DirEntry`` from 3.12; before that only the reparse
    tag answers, which is what :func:`pm.filesystem.is_junction` reads.
    """
    check = getattr(entry, "is_junction", None)
    return bool(check()) if check is not None else is_junction(Path(entry))


def _rows(report: Report, bucket: str) -> list[tuple[str, str]]:
    """``(name, note)`` pairs for one bucket, in the order the report stores them."""
    if bucket == "misplaced":
        return [
            (
                entry.name,
                _MISPLACED_WHY[entry.reason].format(belongs=entry.belongs)
                + (f", under {entry.grouping}" if entry.grouping else ""),
            )
            for entry in report.misplaced
        ]
    if bucket == "legacy":
        return [(entry.name, f"-> {entry.canonical}") for entry in report.legacy]
    if bucket == "duplicates":
        return [
            (entry.name, f"also at {entry.destination}; a reader gets {entry.serves}")
            for entry in report.duplicates
        ]
    if bucket == "shadows":
        return [
            (entry.path, f"reuses the declared name {entry.declared_by!r}") for entry in report.shadows
        ]
    if bucket == "retired":
        return [(entry.path, entry.reason) for entry in report.retired]
    return [(name, "") for name in getattr(report, bucket)]


def _append_rows(lines: list[str], rows: Sequence[tuple[str, str]]) -> None:
    width = max((len(name) for name, _ in rows), default=0)
    for name, note in rows:
        lines.append(f"  {name.ljust(width)}  {note}".rstrip())
    if not rows:
        lines.append("  (none)")
