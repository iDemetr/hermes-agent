"""Walk a real Hermes home and report every home-root entry the contract does not account for.

Separate from :mod:`hermes_home_layout` on purpose: the tables there have to stay
import-safe DATA with no filesystem access, because every other consumer -- the
directory skeletons, the published contract, the contract test -- imports them. A
validator that touched the disk could not live there without making every one of
those imports do I/O. So the tables declare and this module reads, and the only
thing it imports from ``hermes_constants`` is the one authority on what "populated"
means for a legacy path.

Nine buckets, because they mean different things to whoever reads the report:

``misplaced``
    A name the contract KNOWS, sitting somewhere it should not: a relocated entry
    still at the root (the migration has not run), a filesystem-derived name
    declared relocatable (a ``state.db.<kind>.lock`` beside its database), or a
    declared category that is not a directory. This is the "we have work to do"
    bucket. A row whose destination sits inside a declared second-level grouping
    names that grouping, read from ``hermes_home_layout_deep._SUBCATEGORIES`` -- the one
    place the report can say which grouping it is, since it never walks into one.
``undeclared``
    A name no table accounts for at all. This is the regression bucket: a new
    subsystem dropped a file at the home root and nobody told the contract.
``duplicates``
    A declared relocation whose ROOT copy and whose DESTINATION are both populated.
    Two copies, and the resolver's root-while-populated rule means the disk serves the
    one the contract calls misplaced. Distinct from ``misplaced`` on purpose: that
    bucket says "this belongs elsewhere", this one says "moving it will not be enough,
    there are two trees and a person has to look". Reported, never merged.
``shadows``
    A depth-2 entry that reuses a DECLARED name -- a home-root entry, a category, or a
    second-level name -- while sitting somewhere that name does not belong. This is the
    orphan a re-relocation leaves behind (the previous destination keeps its contents
    after the table moves on) and it is invisible to every other bucket because the
    validator never walks below the root. It is exact rather than sweeping: a child of a
    category whose name collides with nothing declared is feature-owned or derived, and
    ``72`` of those exist on the author's live profile, so a rule over all of them would
    be born red and waived into noise.
``markers``
    A DECLARED marker: a name Hermes writes at the root to be read by a person,
    which no code reads back. This is the bucket neither of the other two could
    hold honestly -- an identity file is read by code and a marker is not, an
    unmanaged entry is not Hermes's to have written and a marker is -- so a marker
    that landed in either would have been a false statement about the contract in
    exchange for not crying wolf. Naming it here is the third thing: DECLARED, and
    INERT. It is never a failure, and it is reported so the operator can see that
    the file at their root is accounted for rather than tolerated.
``conflicts``
    The lines frozen in ``logs/layout-conflicts.json``, the journal the migration writes
    when it REFUSES to merge two populated trees. Read here because nothing else reads it:
    a refusal that leaves no trace is a refusal the operator never learns about, and it is
    a statement about a path this report is already about. Never a failure on its own --
    the ``duplicates`` bucket is the verdict, this is the reason.
``retired``
    A ``RETIRED_LAYOUT_PATHS`` row the operator has decided to keep where it is. Reported
    so the directory is accounted for rather than tolerated, and never a failure. Not a
    ratchet and not a baseline: see :class:`hermes_home_layout.RetiredPath`.
``unmanaged``
    The operator's own files (``.git``, ``.gitignore``, ``.gitattributes``, the
    convergence marker). Informational only, never a failure -- a validator that
    calls ``.git`` a violation cries wolf on every real machine.
``legacy``
    A ``LEGACY_ALIASES`` path still present AND populated. Not a failure either:
    the migration that moves it is what retires it, and deleting the directory by
    hand is what loses the data.

What this module may touch: one ``iterdir()`` of the home, one ``iterdir()`` of each
declared category that is a real directory (so a depth-2 name can be judged -- never a
link, and never a second level), the legacy population check, and ONE file's contents:
the conflict journal, and only when it exists. It never writes, and never resolves a
link out of the home. A symlink or junction is judged by NAME, because ``lsp`` and
``pets`` in a real profile are junctions into a shared tree and listing one would
classify the target's contents rather than this home's layout.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import hermes_home_layout as layout
import hermes_home_layout_deep as deep
# The authority on "populated", imported rather than reimplemented. An EMPTY
# legacy directory deliberately does not count: install scaffolding and a manual
# mkdir both create bare stubs, and honouring one would shadow the canonical path
# with a directory holding no data (the #27602 pairing-store regression). A
# reimplementation here would drift from that rule the first time it was
# rationalised differently -- and the rule is the whole reason a legacy entry is
# not simply "a name that exists".
from hermes_constants import _legacy_path_has_content, get_hermes_category_path
# The journal's file name, imported from the module that WRITES it: a second literal here
# would be a filename nobody renames together.
from hermes_home_layout_safety import CONFLICT_JOURNAL_NAME
# The Path-level junction authority, for the one place this module descends a level
# (``_descendable``). The ``DirEntry`` twin below answers the same question from a listing, and
# neither alone is enough: on 3.11 the reparse tag is the ONLY way to tell a junction from a
# plain directory, and a junction here is ``lsp``/``pets`` pointing at a shared tree.
from pm.filesystem import is_junction

# A bucket header, and the gloss that says why anyone should care about it.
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

# Why a name is misplaced, per reason. The value is the trailing note, so the
# report can say where the entry belongs instead of only that it is wrong.
_MISPLACED_WHY: dict[str, str] = {
    "relocated": "belongs at {belongs}",
    "derived": "belongs under category {belongs}",
    "not-a-directory": "is a declared category, but not a directory",
}


@dataclass(frozen=True)
class Misplaced:
    """A home-root entry the contract knows and that is in the wrong place.

    A name at the root is misplaced whether or not its canonical path exists. A
    half-done migration leaves BOTH, and the root copy is the stale one, so the
    verdict is taken from the root alone -- which is also the only way to take it
    without walking into directories that may be junctions pointing out of the
    home.

    ``grouping`` is the declared second-level grouping the destination sits in
    (``cache/models``), or ``""``. The validator never walks INTO a category -- that is
    what keeps it off the junctions ``lsp`` and ``pets`` really are -- so this is the one
    place the report can say which grouping an entry belongs to, and it comes from
    :data:`hermes_home_layout_deep._SUBCATEGORIES` rather than from parsing the path.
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

    ``serves`` is the path a READER gets today, not the one the contract wants: the
    resolver's rule is root-while-populated, so a duplicate is precisely the state where the
    disk serves the misplaced copy. Spelled as a field rather than recomputed by the caller so
    the report cannot disagree with the resolver about which copy is live.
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
    """What one check of one home found, in every bucket, sorted.

    Sorted rather than in directory-listing order: ``undeclared_entries`` keeps
    the inventory order on purpose because its caller is reading a listing, but a
    validator report is read repeatedly and diffed between runs, and stable
    ordering is the only thing that makes ``a > b`` mean anything.
    """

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

        ``markers``, ``conflicts``, ``retired``, ``unmanaged`` and ``legacy`` are excluded on
        purpose, each for its own reason. A marker is a receipt: declared, and read by nobody, so
        there is nothing to fix about it. A conflict line is the REASON behind a duplicate, and
        the duplicate is the verdict -- failing twice for one pair would make the count a lie.
        A retired path is a decision, not a defect. A populated legacy path is a home the
        fallback is still serving correctly, and the migration is what retires it -- calling it
        broken would make the check fight the fix.
        """
        return bool(self.misplaced or self.undeclared or self.duplicates or self.shadows)

    def as_dict(self) -> dict:
        """The report as plain JSON-able data, for a caller that wants to keep it."""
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

    Takes the home as an argument and never resolves the real one, so it is
    testable against a temp directory; ``scripts/check_home_layout.py`` is the
    wrapper that answers "which home is mine". A home that does not exist is not
    an error: a fresh install legitimately has no profile yet, and a check that
    raised there would make the validator unusable exactly when it is most useful.

    Every side is handled by the same table-driven buckets — there is no branch on
    ``side`` below this guard, and that is the assertion worth making: the install
    side used to be unreachable here precisely because the guard named two roots,
    so a caller handed this module an install root got a ``ValueError`` rather than a
    verdict. ``_legacy_path_has_content`` needs no special case either — it is asked
    whether a path holds content, not which root it is under.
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
    """Home-root entries the contract knows and that are not where it puts them.

    Resolution order mirrors :func:`hermes_home_layout.classify` -- a category is
    checked for being a directory first, then the placement table, then the derived
    table. Pinned identity files are absent from all three: they are files that
    MUST sit at the root, so their presence there is the contract, not a violation.
    """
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
            # ADJACENT derived names (a SQLite ``-wal``/``-shm``) carry category
            # None and are left alone: they belong beside their base forever.
            found.append(Misplaced(name, "derived", derived[0], _grouping(side, name)))
    return tuple(sorted(found, key=lambda entry: entry.name))


def _grouping(side: str, name: str) -> str:
    """The declared second-level grouping *name* belongs under, or ``""``.

    Asked of the subcategory TABLE rather than read off the destination string, so a
    grouping that exists only as a path prefix -- the state ``subcategory_disagreements``
    exists to catch -- cannot be reported as a grouping here.
    """
    subcategory = deep.classify_subcategory(side, name)
    return subcategory.name if subcategory is not None else ""


def _undeclared(side: str, names: Sequence[str]) -> tuple[str, ...]:
    """Home-root entries no table accounts for.

    Legacy alias heads are excluded: ``image_cache`` is in no table, so
    ``undeclared_entries`` would call it a regression when it is the oldest
    placement rule in the codebase. It belongs in the ``legacy`` bucket, which
    knows the emptiness rule, and reported twice it is twice as alarming.
    """
    legacy_heads = {alias.split("/", 1)[0] for alias, _ in layout.LEGACY_ALIASES}
    candidates = [name for name in names if name not in legacy_heads]
    return tuple(sorted(layout.undeclared_entries(side, candidates)))


def _duplicates(side: str, home: Path) -> tuple[Duplicate, ...]:
    """Declared relocations whose root copy AND destination are both populated.

    Both sides are judged by the resolver's own emptiness rule, so "populated" means the
    same thing here as it does to a reader -- a bare destination directory a migration
    created is not a second copy, and calling it one would make every half-started move a
    duplicate. A row whose destination is the name itself is identity, not a relocation.
    """
    found: list[Duplicate] = []
    for name, destination in sorted(layout.root_entries(side).items()):
        if destination == name:
            continue
        root_populated = _legacy_path_has_content(home / name)
        if not root_populated or not _legacy_path_has_content(home / destination):
            continue
        # Last line of ``_contract_home_path``: a populated root copy is what a reader gets.
        serves = name if root_populated else destination
        found.append(Duplicate(name, destination, serves))
    return tuple(found)


def _shadows(side: str, entries: Sequence[Path]) -> tuple[Shadow, ...]:
    """Depth-2 entries that reuse a declared name while not being where it belongs.

    One level down, not a tree walk: a declared category that is a REAL directory is listed
    once, and only a child whose name another side or a second-level row already owns is
    reported. Links are never listed -- ``lsp`` and ``pets`` are junctions into a shared tree,
    and judging their target's children against this home's names is the false positive that
    would get the whole check waived. A category owned wholesale by a wildcard row
    (``skills/*``) is skipped for the same reason: its children are the feature's, not the
    contract's.

    Exact by construction rather than by an exception list: the exclusion set is
    "every destination, every category path, every declared second-level path", so a
    legitimate child is excluded by being PLACED somewhere, not by being known.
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

    Built from both sides of the contract plus the second level, because the orphan this
    catches is cross-sided by nature: ``state/bot_relay`` reuses a DATA-side name in a
    profile, and a report that only knew the profile side would call it an ordinary child.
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
    """Split the findings into the live ones and the ones the operator retired.

    A retired path moves its line to the ``retired`` bucket and STOPS being a failure; it is
    still printed, because "the operator knows" and "nobody can see it" are different states
    and only the first is acceptable. No ratchet and no counter: this reads the table, it
    never writes it.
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

    Read rather than recomputed: the journal is the migration's own account of why it would
    not merge two populated trees, and asking the safety classifier again would be a second
    opinion about a decision already taken. A missing, half-written or corrupt journal is
    silence -- this check reports a home, it does not fail one because a temp file was caught
    mid-write.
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

    The alias table is global rather than per-side, which is right: ``get_hermes_dir``
    resolves a legacy path against whichever home it is given, so a data root can
    carry one too. The head of an alias is what a root listing yields -- a home
    holding ``whatsapp/session`` lists ``whatsapp`` -- so aliases are grouped by
    their first segment and consulted only for a name the listing actually has.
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

    A symlink or junction counts WITHOUT being resolved, and that is DELIBERATE rather than
    merely convenient. ``lsp`` and ``pets`` are declared as categories that MAY be a link to one
    shared tree (``hermes_home_layout.SHARED_CATEGORY_LINKS``, at ``<data root>/shared/<name>``),
    so on a real machine they ARE junctions in a real profile home. Following one would classify
    the target's contents -- another tree, shared with every other profile -- against THIS home's
    contract, and report as violations every name in it that this home never declared. Judged by
    NAME, the link is exactly what the table declares it to be: a directory, called ``lsp``,
    holding whatever it holds.

    The mirror of this decision is the removal guard
    (:func:`hermes_home_layout_remove.remove_tree_unless_link`), which is what makes declaring the
    convention safe to have: a link is never walked INTO here, and never recursed into on the way
    out. Neither half alone would do -- validating the contents of a tree this home does not own,
    or unlinking a link that the validator had already descended through.
    """
    if entry.is_symlink() or _is_junction(entry):
        return True
    return entry.is_dir()


def _is_junction(entry: Path | os.DirEntry) -> bool:
    """True when *entry* is a Windows junction (a mount-point reparse point).

    The module's ONE junction predicate, asked by both places it matters: the category check
    (a link counts as a directory, and is judged by NAME) and the depth-2 descent (a link is
    never listed). Prefers the stdlib method where it exists and falls back to
    :func:`pm.filesystem.is_junction`, which reads the reparse tag; that fallback is the only
    thing that answers at all before 3.12, on both a ``Path`` and an ``os.DirEntry``.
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
    """Append a name column padded to the widest name, so notes line up."""
    width = max((len(name) for name, _ in rows), default=0)
    for name, note in rows:
        lines.append(f"  {name.ljust(width)}  {note}".rstrip())
    if not rows:
        lines.append("  (none)")
