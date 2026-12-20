"""Move a Hermes home's payload onto the paths the layout contract declares.

Two relocations share this module: the machine payload (launchers, PM tool store, install
identity) from the data root onto the install root, and each home's relocated categories from
the home root into their category directories. Both read their entry lists from
``hermes_home_layout`` and ``hermes_home_layout_deep`` instead of holding a copy, so the mover
cannot fall behind the contract, and readers resolve through the same table, so no file
straddles two spellings.

Rules both passes follow:

* only declared entries move; pinned identity files are refused, and a name the contract
  declares ADJACENT is structurally unreachable from any relocation list;
* a collision is never guessed at -- an equal-time conflict is left for a human; directories
  merge as a unit; a derived LOCK merges destination-wins, because a date merge would hand a
  live holder a new inode under its feet (:func:`merge_tree`);
* re-running is a no-op: a drained source has nothing left to move, which is why the profile
  side writes no marker of its own -- a marker is a home-root entry the validator would
  report as undeclared.

The user PATH is not handled here: :func:`hermes_cli._install_repair.migrate_windows_bin_path`.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

import hermes_home_layout as layout
import hermes_home_layout_deep as layout_deep
import hermes_home_layout_safety as safety

# Machine convergence marker, written once the payload has converged, on the install
# side beside the payload it describes. A later run reads it instead of re-probing.
MARKER_NAME = ".machine-root-migrated.json"

# The human-readable record of the same campaign, at the data root: Markdown, prose, and
# nothing branches on it. Declared in ``hermes_home_layout.DATA_ROOT_MARKERS`` so the
# validator knows the name.
RECEIPT_NAME = "MIGRATED_TO_LAYOUT_CONTRACT.md"


@dataclass(frozen=True)
class PayloadEntry:
    """One machine-scoped path, relative to whichever root holds it.

    ``merge`` is the collision rule, and it is not uniform. ``date`` merges file by file,
    newest wins -- right for a directory of loose executables, where the same name can be
    two generations of one thing. ``unit`` treats a same-named subdirectory as indivisible,
    because it is the SAME artifact already unpacked in both places; merging it per file
    would leave a store whose halves came from different extractions.

    ``probe`` entries move only when they look like the thing they claim to be: the legacy
    source root is not derivable from the environment, so a shape check is what stops the
    pass adopting a same-named directory that belongs to something else.
    """

    relpath: str
    merge: str = "unit"
    probe: str | None = None

# The machine side of the layout: installed, re-downloadable or identity state, never user
# content. `shared/` is absent -- the shared auth store is credential state and stays at the
# data root.
MACHINE_PAYLOAD: tuple[PayloadEntry, ...] = (
    PayloadEntry("bin", merge="date"),
    PayloadEntry("tools"),
    PayloadEntry("installs"),
    PayloadEntry("cache/partials"),
    PayloadEntry("cache/uv"),
    PayloadEntry("install_id", merge="date"),
    # Build receipts describe the INSTALLATION, not user data: the next build overwrites
    # them, and what they describe is the checkout's own artifacts.
    PayloadEntry("cache/desktop-build-stamp.json", merge="date"),
    PayloadEntry("cache/web-ui-build-stamp.json", merge="date"),
)

# The pre-split payload source: <data root>/../tools, from when HERMES_HOME was the whole
# tree. Only the tool store is probed there -- it is the entry large enough to be missed, and
# `install.ps1` gives it a shape worth checking.
LEGACY_SPLIT_PAYLOAD: tuple[PayloadEntry, ...] = (
    PayloadEntry("tools", probe="uv-store"),
)

# Names this module already moves onto the install side, so the data-side pass must not claim
# them: one name, one home. Derived from MACHINE_PAYLOAD so a payload entry added there is
# excluded automatically rather than by a second list that could forget.
INSTALL_ROOT_OWNED_ENTRIES: frozenset[str] = frozenset(
    entry.relpath for entry in MACHINE_PAYLOAD
)


@dataclass
class MigrationReport:
    """What the run did, for the caller to log and for the test to assert on."""

    install_root: Path
    data_root: Path
    moved: list[str] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)
    identical: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    sources: list[Path] = field(default_factory=list)
    # The refusals that came from the PROTECTED rules rather than from the filesystem. Also
    # in ``conflicts``, which every reader already prints; listed here too so a caller can
    # tell the two apart without parsing a sentence.
    blocked: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.moved or self.merged or self.identical)

    def as_dict(self) -> dict:
        return {
            "installRoot": str(self.install_root),
            "dataRoot": str(self.data_root),
            "sources": [str(p) for p in self.sources],
            "moved": sorted(self.moved),
            "merged": sorted(self.merged),
            "identical": sorted(self.identical),
            "kept": sorted(self.kept),
            "conflicts": sorted(self.conflicts),
            "blocked": sorted(self.blocked),
        }


def _mtime(path: Path) -> int:
    return int(path.stat().st_mtime)


def _looks_like_uv_store(path: Path) -> bool:
    """Is *path* the tool store ``install.ps1`` staged (a pinned uv entry)?"""
    if not path.is_dir():
        return False
    try:
        return any(
            child.is_dir() and child.name.startswith("uv-") and any(child.iterdir())
            for child in path.iterdir()
        )
    except OSError:
        return False


def merge_tree(
    src: Path,
    dst: Path,
    *,
    mode: str = "unit",
    policy: safety.CollisionPolicy | None = None,
) -> tuple[str, list[str]]:
    """Merge *src* into *dst*. Returns (action, conflicts), and never raises.

    ``action`` is ``moved`` (there was no destination), ``merged``, ``identical``,
    ``absent``, or ``conflict`` -- an unresolvable collision, left in place for a human.

    ``mode="date"`` merges file by file on mtime, newest wins. ``mode="unit"`` (tool and
    dependency trees) drops the source copy of a same-named entry whole: it is the same
    artifact already unpacked in both places, and interleaving two extractions by timestamp
    leaves a store that looks complete and is not. ``mode="destination-wins"`` applies that
    to a top-level file as well, for derived locks -- ``flock``/``msvcrt.locking`` ride the
    open file description, so a date merge would rename a new inode over a live holder's and
    two processes would each believe they hold the lock.

    ``policy`` decides whether the two paths may meet at all; a refusal becomes a conflict,
    never an exception, because a layout repair must not fail a CLI start.
    """
    conflicts: list[str] = []
    if not src.exists() and not src.is_symlink():
        return "absent", conflicts
    if src.is_symlink() or src.is_file():
        decision = policy.decide(src, dst) if policy is not None else None
        if decision is not None and decision.blocked:
            conflicts.append(policy.conflict_text(src, dst, decision))
            return "conflict", conflicts
        if decision is not None and decision.action in (
            safety.DESTINATION_WINS,
            safety.IDENTICAL,
        ):
            _discard_file(src, conflicts)
            return (
                "merged" if decision.action == safety.DESTINATION_WINS else "identical"
            ), conflicts
        if mode == "destination-wins" and (dst.exists() or dst.is_symlink()):
            _discard_file(src, conflicts)
            return "merged", conflicts
        return _merge_file(src, dst, conflicts, policy=policy, decision=decision), conflicts
    if not dst.exists():
        _move_entry(src, dst, conflicts)
        return "moved", conflicts
    decision = policy.decide(src, dst) if policy is not None else None
    if decision is not None and decision.blocked:
        conflicts.append(policy.conflict_text(src, dst, decision))
        return "conflict", conflicts
    if decision is not None and decision.action in (safety.DESTINATION_WINS, safety.IDENTICAL):
        _discard_tree(src, conflicts)
        return ("merged" if decision.action == safety.DESTINATION_WINS else "identical"), conflicts
    for child in sorted(src.iterdir()):
        target = dst / child.name
        if mode in ("unit", "destination-wins") and target.is_dir() and not target.is_symlink() and child.is_dir():
            child_decision = policy.decide(child, target) if policy is not None else None
            if child_decision is not None and child_decision.blocked:
                conflicts.append(policy.conflict_text(child, target, child_decision))
                continue
            if child_decision is not None and child_decision.action in (
                safety.DESTINATION_WINS,
                safety.IDENTICAL,
            ):
                _discard_tree(child, conflicts)
                continue
            if child_decision is not None:
                _, sub = merge_tree(child, target, mode=mode, policy=policy)
                conflicts.extend(sub)
                continue
            _discard_tree(child, conflicts)
            continue
        if mode in ("unit", "destination-wins") and target.exists() and child.is_file():
            child_decision = policy.decide(child, target) if policy is not None else None
            if child_decision is not None and child_decision.blocked:
                conflicts.append(policy.conflict_text(child, target, child_decision))
                continue
            if child_decision is not None and child_decision.action in (
                safety.DESTINATION_WINS,
                safety.IDENTICAL,
            ):
                _discard_file(child, conflicts)
                continue
            if child_decision is not None:
                _merge_file(
                    child, target, conflicts, policy=policy, decision=child_decision
                )
                continue
            # A unit's own files belong to the destination's copy: a timestamp merge would let
            # an abandoned store's newer facts.json orphan every directory it stops naming.
            _discard_file(child, conflicts)
            continue
        if child.is_symlink() or child.is_file():
            _merge_file(child, target, conflicts, policy=policy)
        else:
            _, sub = merge_tree(child, target, mode=mode, policy=policy)
            conflicts.extend(sub)
    try:
        src.rmdir()  # only succeeds once fully drained
    except OSError:
        pass  # leftovers stay put; the next run re-reads them
    return "merged", conflicts


def _move_entry(src: Path, dst: Path, conflicts: list[str]) -> None:
    """Move *src* onto *dst*, reporting a refusal rather than raising.

    On Windows a live holder makes the move a ``PermissionError``; reported as a conflict, so
    the source stays and the next run retries it once the holder is gone.
    """
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
    except OSError as exc:
        conflicts.append(f"{src} (in use: {exc.strerror or exc})")


def _discard_file(path: Path, conflicts: list[str]) -> None:
    """Remove a source file the destination supersedes; a refusal is a conflict.

    On Windows a loaded ``.pyd`` is locked, and calling that a success would hide a duplicate
    still on disk.
    """
    try:
        path.unlink()
    except OSError as exc:
        conflicts.append(f"{path} (in use: {exc.strerror or exc})")


def _discard_tree(path: Path, conflicts: list[str]) -> None:
    """Remove a source subtree the destination supersedes, whole; a refusal is a conflict.

    Link-aware: the discarded thing may be a junction to a shared category, and unlinking its
    contents instead of its entry would take the shared tree with it.
    """
    from hermes_home_layout_remove import remove_tree_unless_link

    try:
        remove_tree_unless_link(path)
    except OSError as exc:
        conflicts.append(f"{path} (in use: {exc.strerror or exc})")


def _merge_file(
    src: Path,
    dst: Path,
    conflicts: list[str],
    *,
    policy: safety.CollisionPolicy | None = None,
    decision: safety.Decision | None = None,
) -> str:
    """Move one file onto *dst* by modification time. Never guesses.

    With a *policy*, a protected pair that differs is a conflict and one holding the same
    bytes is settled by dropping the source. *decision* is passed in when the caller already
    made it, so a large file is hashed once rather than twice.
    """
    if policy is not None:
        decision = decision if decision is not None else policy.decide(src, dst)
        if decision.blocked:
            conflicts.append(policy.conflict_text(src, dst, decision))
            return "conflict"
        if decision.action in (safety.DESTINATION_WINS, safety.IDENTICAL):
            _discard_file(src, conflicts)
            return "merged" if decision.action == safety.DESTINATION_WINS else "identical"
    if not (dst.exists() or dst.is_symlink()):
        before = len(conflicts)
        _move_entry(src, dst, conflicts)
        return "conflict" if len(conflicts) > before else "moved"
    try:
        if src.is_symlink() or not src.is_file() or not dst.is_file():
            conflicts.append(str(src))
            return "conflict"
        src_mtime, dst_mtime = _mtime(src), _mtime(dst)
        if src_mtime > dst_mtime:
            dst.unlink()
            shutil.move(str(src), str(dst))
            return "merged"
        if src_mtime == dst_mtime and src.read_bytes() == dst.read_bytes():
            src.unlink()  # the destination already holds this exact file
            return "identical"
        conflicts.append(str(src))
    except OSError:
        conflicts.append(str(src))
    return "conflict"


def candidate_sources(data_root: Path, install_root: Path) -> list[Path]:
    """Roots that may still hold the machine payload, most specific first.

    The data root is what the split layout produced; its parent is the pre-``current``
    generation, which is not derivable from the environment and so is only consulted through
    a shape check.
    """
    sources = [data_root]
    parent = data_root.parent
    if parent != data_root and parent.name == ".hermes" and not (parent / "profiles").is_dir():
        sources.append(parent)
    return [s for s in sources if s != install_root and s.is_dir()]


def marker_path(install_root: Path) -> Path:
    return install_root / MARKER_NAME


def read_marker(install_root: Path) -> dict | None:
    try:
        return json.loads(marker_path(install_root).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def migrate_machine_root(
    install_root: Path | None = None,
    data_root: Path | None = None,
    *,
    write_marker: bool = True,
) -> MigrationReport:
    """Move the machine payload from the data root onto the install root.

    Returns what happened. Never raises for an ordinary filesystem refusal --
    an unreadable or locked source is recorded as a conflict so the caller can
    report it without failing an update.
    """
    from hermes_constants import get_default_hermes_root, get_install_root_dir

    install = Path(install_root) if install_root is not None else Path(get_install_root_dir())
    data = Path(data_root) if data_root is not None else Path(get_default_hermes_root())
    report = MigrationReport(install_root=install, data_root=data)

    if install == data:
        return report  # single-tree layout: the payload is already in place

    sources = candidate_sources(data, install)
    report.sources = sources
    if not sources:
        return report

    marker_written = False
    for source in sources:
        for entry in _entries_for(source, sources):
            src, dst = source / entry.relpath, install / entry.relpath
            if not src.exists() and not src.is_symlink():
                continue
            if entry.probe and not _PROBES[entry.probe](src):
                report.kept.append(str(src))
                continue
            action, conflicts = merge_tree(src, dst, mode=entry.merge)
            report.conflicts.extend(conflicts)
            if action in ("moved", "merged", "identical"):
                getattr(report, action).append(str(src))

    if write_marker and report.changed and not report.conflicts:
        marker_written = _write_marker(install, report)
    if report.changed:
        write_layout_receipt(data, machine_marker=marker_written)
    return report


_PROBES = {"uv-store": _looks_like_uv_store}


def _entries_for(source: Path, sources: list[Path]) -> tuple[PayloadEntry, ...]:
    """The pre-split probe applies only to the legacy root, not the data root."""
    if len(sources) > 1 and source == sources[-1]:
        return LEGACY_SPLIT_PAYLOAD
    return MACHINE_PAYLOAD


def _write_marker(install_root: Path, report: MigrationReport) -> bool:
    """Publish the machine convergence marker. Returns whether it landed."""
    try:
        install_root.mkdir(parents=True, exist_ok=True)
        marker_path(install_root).write_text(
            json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        return False  # the marker is an audit aid, never a precondition
    return True


@dataclass(frozen=True)
class SubcategoryRelocation:
    """One entry a declared second-level grouping has to gather.

    ``source`` and ``target`` are both CATEGORY-relative
    (``cache/openrouter_model_metadata.json`` -> ``cache/models/openrouter_model_metadata.json``);
    ``target`` is read off the placement table, never built by joining names.
    """

    subcategory: str
    name: str
    source: str
    target: str
    merge: str = "date"

# ---------------------------------------------------------------------------
# Profile side: a home-root cache entry relocates under ``cache/``
# ---------------------------------------------------------------------------

# The profile-home categories this module relocates: an entry in one of them moves out of the
# home root into its category directory. A category missing here is a home-root entry no pass
# can ever move, which the validator reports as ``misplaced`` on every run.
RELOCATED_PROFILE_CATEGORIES: tuple[str, ...] = (
    "cache", "state", "runtime", "logs", "backups", "pending-messages", "skills", "platforms",
)

# The declared deferment to "every placement row's category is in the tuple above": an unlisted
# category is a gap, and the reachability invariant fails on it. Empty today, kept as the place
# the next deferral is declared.
PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS: tuple[str, ...] = ()

# The DATA-root categories this module relocates, same rule. ``state`` and ``cache`` come last
# because a category that moves a live SQLite file wants its companions resolved before the file
# does. ``logs`` carries ``update_receipts`` (TD-4), which nothing writes but which must move.
RELOCATED_DATA_ROOT_CATEGORIES: tuple[str, ...] = ("kanban", "platforms", "cache", "shared", "state", "logs")


def category_relocations(
    side: str = layout.PROFILE,
    category: str | None = None,
) -> tuple[PayloadEntry, ...]:
    """The home-root entries of *category* the contract says belong elsewhere.

    Driven from ``hermes_home_layout`` rather than written out here, so the mover and the
    contract cannot drift. *category* None means every entry the table relocates.

    Merge mode follows the entry's kind, read off the name because the placement table does not
    record it: no extension means a directory, merged as a unit; an extension means a loose
    file, merged by date so a regenerated catalog beats a stale one.

    A name that is both pinned and placed is a hard error rather than a skipped row: identity
    detection reads the pinned files, and moving one makes the home or profile stop being
    recognised. On the DATA side a name :data:`INSTALL_ROOT_OWNED_ENTRIES` already moves onto the
    install root is skipped here, so one name never has two homes.
    """
    if category is not None and category not in layout.category_names(side):
        raise ValueError(
            f"{side} home declares no {category!r} category; "
            f"declared: {', '.join(layout.category_names(side))}."
        )
    placements = layout.root_entries(side)
    pinned = layout.identity_files(side)
    contradicted = sorted(name for name in pinned if name in placements)
    if contradicted:
        raise ValueError(
            f"Pinned identity file(s) {', '.join(contradicted)} carry a placement row in the "
            f"{side} home contract. They are what identity detection reads to decide the home is "
            f"a Hermes home and the profile is live; relocating one makes the profile vanish. "
            f"Remove the row from hermes_home_layout's placement table."
        )
    entries: list[PayloadEntry] = []
    for name in placements:
        if side == layout.DATA and name in INSTALL_ROOT_OWNED_ENTRIES:
            continue
        resolved = layout.classify(side, name)
        if resolved is None or resolved[1] == name:
            continue
        if category is not None and resolved[0] != category:
            continue
        entries.append(PayloadEntry(name, merge="date" if PurePosixPath(name).suffix else "unit"))
    return tuple(entries)


def derived_relocations(
    home: Path,
    side: str = layout.PROFILE,
    category: str | None = None,
) -> tuple[PayloadEntry, ...]:
    """The DERIVED names present at *home* that the contract relocates into *category*.

    The placement table holds literal names and the derived table holds patterns, so neither
    can list what the filesystem derives (``state.db.fts_rebuild.lock``); this is where the two
    meet the disk, with one ``iterdir()``.

    ADJACENT names are excluded structurally: ``classify_derived`` returns ``category=None``
    for them, so a ``-wal``/``-shm``/``-journal`` sidecar cannot reach a relocation list --
    SQLite resolves a sidecar against the EXACT database path, and one that moved would mean a
    corrupted database.

    Merge is ``destination-wins`` for every one of them, because every derived row is a lock:
    its content is a holder record, and a date merge would hand a live holder a new inode.
    """
    if not home.is_dir():
        return ()
    entries: list[PayloadEntry] = []
    for name in sorted(entry.name for entry in home.iterdir()):
        derived = layout.classify_derived(side, name)
        if derived is None or derived[0] is None:
            continue  # not derived, or ADJACENT — never relocated, structurally
        if category is not None and derived[0] != category:
            continue
        entries.append(PayloadEntry(name, merge="destination-wins"))
    return tuple(entries)


def adjacent_derived_names(home: Path, side: str = layout.PROFILE) -> tuple[str, ...]:
    """The ADJACENT derived names present at *home* -- the ones this pass refused to move.

    Reported rather than silently skipped, so a run that walked past ``state.db-wal`` says so and
    a test can assert the refusal instead of inferring it from an absence.
    """
    if not home.is_dir():
        return ()
    return tuple(
        sorted(
            entry.name
            for entry in home.iterdir()
            if (derived := layout.classify_derived(side, entry.name)) is not None
            and derived[0] is None
        )
    )

# SQLite resolves a sidecar against the EXACT database path, so a companion is defined by a
# suffix off its base, not by a contract row: it moves with the database.
_SQLITE_SIDECAR_SUFFIXES: tuple[str, ...] = ("-wal", "-shm", "-journal")

# The one sentence ``report.kept`` carries for an ADJACENT name. A constant because
# ``migrate_profile_home`` reads the path back out of it once the run is assembled.
_ADJACENT_REFUSAL = " (adjacent to its base; never relocated on its own)"


def adjacent_companions(home: Path, base: str, side: str = layout.PROFILE) -> tuple[PayloadEntry, ...]:
    """The names at *home* that belong immediately beside *base*, sorted.

    A base that relocates takes them with it: a lock left at the old root protects a database
    nobody opens any more, and still reports that it holds. Two sources -- the derived table's
    ADJACENT rows and SQLite's sidecar suffixes -- neither expressible as one pattern row.
    Merge is ``destination-wins``, for the reason :func:`derived_relocations` gives.
    """
    if not home.is_dir():
        return ()
    names: set[str] = set()
    for entry in home.iterdir():
        name = entry.name
        derived = layout.classify_derived(side, name)
        if (
            derived is not None and derived[0] is None and derived[1] == base
        ) or any(name == f"{base}{suffix}" for suffix in _SQLITE_SIDECAR_SUFFIXES):
            names.add(name)
    return tuple(PayloadEntry(name, merge="destination-wins") for name in sorted(names))


def _move_unit(
    base_src: Path,
    base_dst: Path,
    companions: tuple[PayloadEntry, ...],
    base_merge: str,
    *,
    policy: safety.CollisionPolicy | None = None,
) -> tuple[list[tuple[str, Path, Path]], list[str]]:
    """Move *base* and its ADJACENT companions as ONE unit. Return (actions, conflicts).

    Each action is ``(merge_tree verdict, source, destination)`` in the order they happened, so
    a caller reports exactly what moved and :func:`_undo_companions` knows what to put back.

    Companions move FIRST and the base LAST; a companion that cannot move puts the whole unit
    back, because a base that moved without its locks leaves them flocking a file beside a
    database nobody opens. Rollback is renames only -- a merge that dropped a source copy cannot
    be undone, so a companion the destination already has counts as moved.
    """
    actions: list[tuple[str, Path, Path]] = []
    conflicts: list[str] = []
    for companion in companions:
        src = base_src.parent / companion.relpath
        dst = base_dst.parent / companion.relpath
        if not src.exists() and not src.is_symlink():
            continue
        action, entry_conflicts = merge_tree(src, dst, mode=companion.merge, policy=policy)
        conflicts.extend(entry_conflicts)
        if action not in ("moved", "merged", "identical"):
            _undo_companions(actions, conflicts)
            conflicts.append(
                f"{base_src} (companion {companion.relpath} did not move; the base stays beside it)"
            )
            return [], conflicts
        actions.append((action, src, dst))
    action, entry_conflicts = merge_tree(base_src, base_dst, mode=base_merge, policy=policy)
    conflicts.extend(entry_conflicts)
    if action not in ("moved", "merged", "identical"):
        _undo_companions(actions, conflicts)
        conflicts.append(f"{base_src} (its companions were put back; the unit stays whole)")
        return [], conflicts
    actions.append((action, base_src, base_dst))
    return actions, conflicts


def _undo_companions(actions: list[tuple[str, Path, Path]], conflicts: list[str]) -> None:
    """Put the companions a half-finished unit already moved back beside the base.

    Only ``moved`` is undone, and only by a rename: a ``merged`` companion's source copy is
    already gone, and putting it back would resurrect a lock that was never held.
    """
    for action, src, dst in reversed(actions):
        if action != "moved":
            continue
        _move_entry(dst, src, conflicts)
    actions.clear()


def _legacy_dirs(side: str, category: str) -> tuple[tuple[str, str], ...]:
    """``(legacy_dir, canonical)`` pairs whose canonical home is under *category*.

    One table, two verdicts, because both ask the same question of the same row: what does this
    alias hold right now. A POPULATED alias is still being served -- ``get_hermes_dir`` hands
    back the root spelling while it holds anything -- so it must MOVE. An EMPTY one is a scaffold
    stub the reader already ignores, so it can be removed.
    """
    return tuple(
        (alias, canonical)
        for alias, canonical in layout.LEGACY_ALIASES
        if "/" not in alias and canonical.split("/", 1)[0] == category
    )


def migrate_category_root(
    home: Path | None = None, *, category: str, side: str = layout.PROFILE
) -> MigrationReport:
    """Move one home's *category* root entries under their declared directory.

    Three sources reach the same :func:`merge_tree` call: the literal placement rows
    (:func:`category_relocations`), the filesystem-derived names no table can list
    (:func:`derived_relocations`), and what a declared second-level grouping gathers
    (:func:`_move_subcategory_entries`).

    A literal entry moves as a unit with the names declared beside it (:func:`_move_unit`),
    which is what keeps ``kanban.db``, its locks and its sidecars together.

    Idempotent: an entry whose source is already drained is not a row the report records, and a
    home that never held one is a no-op. Never raises for an ordinary filesystem refusal -- a
    locked or unreadable source is a conflict, so a bootstrap can log it without failing a start.
    """
    from hermes_constants import _legacy_path_has_content, get_default_hermes_root, get_hermes_home

    if home is not None:
        base = Path(home)
    else:
        base = Path(get_default_hermes_root() if side == layout.DATA else get_hermes_home())
    # One root, not two: the field names are the machine root's so one report shape serves both.
    report = MigrationReport(install_root=base, data_root=base)
    if not base.is_dir():
        return report

    policy = safety.CollisionPolicy(home=base, side=side)

    # A rename into the category root must precede entries placed inside it: otherwise this pass's
    # own arrivals make the safety policy refuse a unit that would have moved onto an absent root.
    literal = tuple(sorted(
        category_relocations(side, category),
        key=lambda entry: (
            _category_destination(base, side, entry.relpath) != base / category,
            entry.relpath,
        ),
    ))
    relocating = {entry.relpath for entry in literal}
    # Over the whole home, not the category: a sidecar is declared beside its BASE, so every
    # category pass over one home reaches it. Collapsed when the run is assembled.
    for name in adjacent_derived_names(base, side):
        derived = layout.classify_derived(side, name)
        if derived is not None and derived[1] in relocating:
            continue  # travels with its base below; naming it as refused would be a lie
        report.kept.append(f"{base / name}{_ADJACENT_REFUSAL}")

    for entry in literal:
        src, dst = base / entry.relpath, _category_destination(base, side, entry.relpath)
        if not src.exists() and not src.is_symlink():
            continue
        if policy.classify(src) == safety.DB_UNIT:
            # The verdict is about the base AND its sidecars, so it is made before anything
            # moves: a base moved while a destination WAL stayed behind is a corrupted database.
            decision = safety.decide_database_unit(src, dst)
            if decision.blocked:
                _record_refusal(report, policy.conflict_text(src, dst, decision))
                continue
        actions, conflicts = _move_unit(
            src,
            dst,
            adjacent_companions(base, entry.relpath, side),
            entry.merge,
            policy=policy,
        )
        _extend_conflicts(report, conflicts)
        for action, moved, _destination in actions:
            getattr(report, action).append(str(moved))

    for entry in derived_relocations(base, side, category):
        src, dst = base / entry.relpath, _category_destination(base, side, entry.relpath)
        if not src.exists() and not src.is_symlink():
            continue
        action, conflicts = merge_tree(src, dst, mode=entry.merge, policy=policy)
        _extend_conflicts(report, conflicts)
        if action in ("moved", "merged", "identical"):
            getattr(report, action).append(str(src))

    _move_subcategory_entries(base, side, report, policy=policy)

    for legacy, canonical in _legacy_dirs(side, category):
        path = base / legacy
        if not path.is_dir():
            continue
        if _legacy_path_has_content(path):
            # Still served at the root spelling, so the reader has not converged either: MOVE it,
            # never discard it. A unit merge, because one cache unpacked twice is still one cache.
            actions, conflicts = _move_unit(path, base / canonical, (), "unit", policy=policy)
            _extend_conflicts(report, conflicts)
            for action, moved, _destination in actions:
                getattr(report, action).append(str(moved))
            continue
        # An empty stub the reader already ignores; rmdir retires the name.
        try:
            path.rmdir()
            report.moved.append(str(path))
        except OSError as exc:
            report.conflicts.append(f"{path} (in use: {exc.strerror or exc})")

    return report


def subcategory_relocations(
    side: str = layout.PROFILE,
    category: str | None = None,
) -> tuple[tuple[SubcategoryRelocation, ...], ...]:
    """The entries each declared SECOND-LEVEL grouping of *side* has to gather, grouped by it.

    :func:`category_relocations` only reaches ``<home>/<name>``; an entry inside a
    ``hermes_home_layout_deep.Subcategory`` is already under its category and has to move from
    ``<home>/<parent>/<name>`` into the grouping. Both tables are read, never a hand-written list,
    and the destination comes from the placement table (``layout.classify``) so a renamed entry
    lands where the contract says rather than at a name guessed by joining.

    Merge is ``date`` for the loose files and ``unit`` for a directory, decided from the name as
    in :func:`category_relocations`.

    An entry whose SOURCE already equals its TARGET is skipped: handed to :func:`merge_tree` as
    one path twice, it would discard every entry and ``src.rmdir()`` the tree, on every start.
    """
    groups: list[tuple[SubcategoryRelocation, ...]] = []
    for subcategory in layout_deep.subcategories(side):
        if category is not None and subcategory.parent != category:
            continue
        entries: list[SubcategoryRelocation] = []
        for name in subcategory.entries:
            resolved = layout.classify(side, name)
            source = f"{subcategory.parent}/{name}"
            if resolved is None or resolved[1] == name:
                continue  # nothing to gather: the entry never had a loose copy to move
            if resolved[1] == source:
                continue  # source IS the target: merge_tree would discard the tree against itself
            entries.append(
                SubcategoryRelocation(
                    subcategory=subcategory.name,
                    name=name,
                    source=source,
                    target=resolved[1],
                    merge="date" if PurePosixPath(name).suffix else "unit",
                )
            )
        if entries:
            groups.append(tuple(entries))
    return tuple(groups)


def _move_subcategory_entries(
    base: Path,
    side: str,
    report: MigrationReport,
    *,
    policy: safety.CollisionPolicy | None = None,
) -> None:
    """Gather every loose entry of every declared second-level grouping of *side* at *base*.

    Same :func:`merge_tree` and :class:`MigrationReport`, so a collision is never guessed at and
    an equal-time one is left for a human. Idempotent because a drained source is not a row the
    report records -- which matters here, since the loose source directory is written every run.
    """
    for group in subcategory_relocations(side):
        for entry in group:
            src, dst = base / entry.source, base / entry.target
            if not src.exists() and not src.is_symlink():
                continue
            action, conflicts = merge_tree(src, dst, mode=entry.merge, policy=policy)
            _extend_conflicts(report, conflicts)
            if action in ("moved", "merged", "identical"):
                getattr(report, action).append(str(src))


def _category_destination(base: Path, side: str, name: str) -> Path:
    """Where the contract puts home-root (or derived) *name*, as a path under *base*.

    The one place both relocation sources ask, so a literal row and a derived pattern cannot
    resolve through different rules.
    """
    resolved = layout.classify(side, name)
    target = resolved[1] if resolved is not None and resolved[1] != name else None
    if target is None:
        derived = layout.classify_derived(side, name)
        if derived is None or derived[0] is None:
            raise ValueError(f"{name!r} is neither a placed home-root entry nor a relocatable derived name.")
        target = f"{derived[0]}/{name}"
    return base / target


def _merge_category_report(report: MigrationReport, one: MigrationReport) -> None:
    """Fold one category's report into the whole-home report, without repeating a refusal.

    ``kept`` is the field a category pass cannot scope to its own category: the ADJACENT refusal
    is enumerated over the whole home, so every pass reaches the same ``state.db-wal`` and says
    the same sentence. Kept once and sorted, so two runs over an unchanged home produce
    byte-identical reports. The other fields are per-category facts and are extended as they are.
    """
    for field in ("moved", "merged", "identical", "conflicts", "blocked"):
        getattr(report, field).extend(getattr(one, field))
    report.kept.extend(line for line in one.kept if line not in report.kept)
    report.kept.sort()


def _record_refusal(report: MigrationReport, text: str) -> None:
    """Record one protected refusal in BOTH report fields.

    ``conflicts`` is what the manual CLI prints and exits non-zero on; ``blocked`` says which
    refusals the protected rules made rather than the filesystem.
    """
    report.blocked.append(text)
    report.conflicts.append(text)


def _extend_conflicts(report: MigrationReport, conflicts: list[str]) -> None:
    """Add one merge's conflicts to the report, and split out the protected ones.

    Only lines carrying the ``protected:`` marker land in ``blocked``.
    """
    report.conflicts.extend(conflicts)
    report.blocked.extend(line for line in conflicts if f"{safety.BLOCK_PREFIX}:" in line)


def migrate_profile_home(
    home: Path | None = None,
    *,
    categories: tuple[str, ...] = RELOCATED_PROFILE_CATEGORIES,
) -> MigrationReport:
    """Move every relocated category of one profile home, and merge the reports.

    One pass, one report: a caller wants the state of the home, not one paragraph per category.
    A category that raises (a contract that both pins and places one file) stops the pass rather
    than being skipped -- a partial relocation is worse than none.

    Idempotent and markerless: a drained source has nothing left to move, and a marker would be a
    home-root entry the validator reports as undeclared.
    """
    from hermes_constants import get_hermes_home

    base = Path(home) if home is not None else Path(get_hermes_home())
    report = MigrationReport(install_root=base, data_root=base)
    for category in categories:
        _merge_category_report(report, migrate_category_root(base, category=category))
    # A sidecar's refusal is true only if the whole run did not move it: the ``cache`` pass reaches
    # ``state.db-wal`` before the ``state`` pass moves it with its base.
    settled = {*report.moved, *report.merged, *report.identical}
    report.kept = [line for line in report.kept if line.removesuffix(_ADJACENT_REFUSAL) not in settled]
    report.sources.append(base)
    if report.blocked:
        # A refusal that leaves no trace is a refusal nobody learns about.
        safety.write_conflict_journal(base, report.blocked)
    return report


def all_profile_homes(data_root: Path | None = None) -> list[Path]:
    """Every live profile home under the data root, in name order.

    Skips non-directories and the ``.deleted`` tombstone directory. A tombstoned or markerless
    profile is still returned: a report whose membership depended on the health it reports could
    shrink to empty and print "all profiles converged" over nothing.

    Deliberately not ``hermes_cli.profiles._iter_named_profile_dirs``, which answers "which
    profiles may be SERVED"; this answers "which directories exist", links judged the way the
    validator judges them -- a link is a home.
    """
    from hermes_constants import _DELETED_PROFILES_DIR, get_default_hermes_root

    root = Path(data_root) if data_root is not None else Path(get_default_hermes_root())
    profiles = root / "profiles"
    try:
        entries = sorted(profiles.iterdir(), key=lambda entry: entry.name)
    except OSError:
        return []  # no profiles tree at all: nothing to converge, nothing to claim
    return [
        entry
        for entry in entries
        if entry.name != _DELETED_PROFILES_DIR and _is_profile_dir(entry)
    ]


def _is_profile_dir(entry: os.DirEntry) -> bool:
    """Whether *entry* is a directory for this enumerator's purposes, links unfollowed.

    Must agree with the validator's own rule: ``lsp`` and ``pets`` may be a junction into
    ``<data root>/shared``, so ``is_dir()`` alone would drop them on 3.11 and ``resolve()``
    would classify another tree's contents against this home.
    """
    if entry.is_symlink():
        return True
    junction = getattr(entry, "is_junction", None)
    if junction is not None and junction():
        return True
    return entry.is_dir()


def migrate_all_profiles(data_root: Path | None = None) -> list[tuple[Path, MigrationReport]]:
    """Converge EVERY profile home under the data root, one report per home.

    :func:`migrate_profile_home` defaults to the ACTIVE profile, which left fleet coverage to
    chance. This is the check: the existing pass per home, plus the enumeration and iteration.
    """
    return [(home, migrate_profile_home(home)) for home in all_profile_homes(data_root)]


def migrate_data_root(
    root: Path | None = None,
    *,
    categories: tuple[str, ...] = RELOCATED_DATA_ROOT_CATEGORIES,
) -> MigrationReport:
    """Move the DATA root's relocated categories, and merge the reports.

    The data root's twin of :func:`migrate_profile_home`, with ``side`` set; the default root is
    ``get_default_hermes_root()``, the tree the data-side table describes.

    It holds the LIVE kanban database, so a move can collide with a running dispatcher: that is a
    reported conflict, not an exception, and the next start retries it.
    """
    from hermes_constants import get_default_hermes_root

    base = Path(root) if root is not None else Path(get_default_hermes_root())
    report = MigrationReport(install_root=base, data_root=base)
    for category in categories:
        _merge_category_report(
            report, migrate_category_root(base, category=category, side=layout.DATA)
        )
    report.sources.append(base)
    if report.blocked:
        safety.write_conflict_journal(base, report.blocked)
    if report.changed:
        write_layout_receipt(base)
    return report

# ---------------------------------------------------------------------------
# The human record: RECEIPT_NAME at the data root
# ---------------------------------------------------------------------------

# What each machine-payload entry is, in one clause, so the receipt reads as a list a person can
# act on. A relpath with no entry renders with the generic clause.
_PAYLOAD_PURPOSE: dict[str, str] = {
    "bin": "the managed binary directory the PATH entries point at",
    "tools": "the PM tool store: node, uv, ripgrep and the rest",
    "installs": "per-install dependency state",
    "cache/partials": "the PM partial-download cache",
    "cache/uv": "the PM package cache",
    "install_id": "this installation's id",
    "spawn-ledger.json": "the gateway spawn ledger",
    "cache/desktop-build-stamp.json": "the desktop build receipt",
    "cache/web-ui-build-stamp.json": "the web UI build receipt",
}

_GENERIC_PAYLOAD_PURPOSE = "machine payload: installed, re-downloadable, or install identity"


def _data_root_moves() -> tuple[tuple[str, str, str], ...]:
    """``(category, at the data root, lives now at)`` for every data-root relocation.

    Driven from the mover's own two sources, so the receipt cannot name a move the migration does
    not perform. Grouped by destination category, in the order the passes run.
    """
    placements = layout.root_entries(layout.DATA)
    rows: list[tuple[str, str, str]] = []
    for category in RELOCATED_DATA_ROOT_CATEGORIES:
        for entry in category_relocations(layout.DATA, category):
            rows.append((category, entry.relpath, placements[entry.relpath]))
    return tuple(rows)


def _pinned_names(side: str) -> tuple[str, ...]:
    """The pinned identity files of *side*: what deliberately did NOT move."""
    return tuple(sorted(layout.identity_files(side)))


def _adjacent_to_a_pinned_base(side: str) -> tuple[str, ...]:
    """Names derived from a PINNED entry, so they cannot move away from it.

    A derived row whose base the contract *does* relocate is deliberately absent: its companions
    travel with the base (:func:`_move_unit`), and calling that "stayed" would be a lie.
    """
    pinned = set(layout.identity_files(side))
    names: list[str] = []
    for entry in layout.derived_entries(side):
        if entry.category is not None or entry.base not in pinned:
            continue
        stem = entry.base.rsplit(".", 1)[0] if entry.replaces_suffix else entry.base
        # Only a varying middle gets the ``*``: ``state.db-wal`` is a real name, and rendering it
        # ``state.db*-wal`` would read as a glob.
        middle = f"{entry.prefix}*" if entry.prefix else ""
        names.append(f"{stem}{middle}{entry.suffix}")
    return tuple(sorted(set(names)))


def _table(header: tuple[str, ...], rows: tuple[tuple[str, ...], ...]) -> list[str]:
    """A Markdown table padded to its widest cell, so the columns line up in a diff."""
    widths = [max(len(cell) for cell in column) for column in zip(header, *rows)] if rows else [len(h) for h in header]
    lines = ["| " + " | ".join(cell.ljust(width) for cell, width in zip(header, widths)) + " |"]
    lines.append("| " + " | ".join("-" * width for width in widths) + " |")
    for row in rows:
        lines.append("| " + " | ".join(cell.ljust(width) for cell, width in zip(row, widths)) + " |")
    return lines


def _wrap(text: str, *, width: int = 76, indent: str = "") -> list[str]:
    """Wrap *text* to *width*, continuing every line after the first under *indent*."""
    words, lines, current = text.split(), [], indent
    for word in words:
        candidate = f"{current} {word}" if current.strip() else f"{current}{word}"
        if current.strip() and len(candidate) > width:
            lines.append(current)
            current = f"{indent}{word}"
        else:
            current = candidate
    if current.strip():
        lines.append(current)
    return lines or [indent.rstrip()]


def _inline(names: tuple[str, ...]) -> str:
    """A comma-joined run of code spans, for a sentence a person reads rather than parses."""
    return ", ".join(f"`{name}`" for name in names)


def _pinned_bullet(where: str, consequence: str, names: tuple[str, ...]) -> list[str]:
    """One ``-`` bullet: what stayed, why, then the names, wrapped to a readable width."""
    return [f"- Pinned at {where}:"] + _wrap(f"{consequence}: {_inline(names)}", indent="  ")


def render_layout_receipt(*, stamp: str, machine_marker: bool) -> str:
    """The receipt text. Pure: the same *stamp* always renders the same bytes.

    ``stamp`` is passed in rather than read from the clock so the rest of the document stays
    byte-comparable and a test can assert the receipt still names what the contract names.
    """
    lines = [
        "# Hermes home layout",
        "",
        "The layout of both home roots is declared in `hermes_home_layout.py`, one",
        "table per root. The migration recorded here moved the machine payload onto",
        "the install side and the home-root state into the categories those tables",
        "name, so that every path has exactly one declared home. This file is the",
        "historical record of what moved and where.",
        "",
        "`hermes_home_layout.py` is the authority; this is a record of one run, not a",
        "second source of truth. What this work exists to end is two answers to",
        "\"where does this live\" -- one in prose, one in code -- and a receipt nobody",
        "keeps in step with the tables is how those two came to disagree.",
        "",
        f"Run {stamp}.",
    ]
    lines += [
        f"Machine-root marker for this run: `{MARKER_NAME}` at the install root."
        if machine_marker
        else "No machine-root marker was written this run.",
        "",
        "## Moved out of the data root, into a category",
        "",
    ]
    lines += _table(
        ("At the data root", "Lives now at", "Category"),
        tuple((f"`{was}`", f"`{target}`", f"`{category}`") for category, was, target in _data_root_moves()),
    )
    lines += [
        "",
        "## Moved out of the data root, onto the install side",
        "",
    ]
    lines += _table(
        ("At the data root", "Lives now at", "What it is"),
        tuple(
            (f"`{entry.relpath}`", f"`<install root>/{entry.relpath}`",
             _PAYLOAD_PURPOSE.get(entry.relpath, _GENERIC_PAYLOAD_PURPOSE))
            for entry in MACHINE_PAYLOAD
        ),
    )
    data_pinned, profile_pinned = _pinned_names(layout.DATA), _pinned_names(layout.PROFILE)
    adjacent = tuple(sorted(set(_adjacent_to_a_pinned_base(layout.DATA)) | set(_adjacent_to_a_pinned_base(layout.PROFILE))))
    lines += ["", "## What deliberately did not move", ""]
    lines += _pinned_bullet(
        "the data root",
        "identity detection reads these to decide a root is a Hermes root, so "
        "moving one makes the root stop being recognised",
        data_pinned,
    )
    lines += _pinned_bullet(
        "a profile home",
        "identity detection reads these to decide a profile is live, so moving one "
        "makes the profile stop being listed, served and resolvable with `-p`",
        profile_pinned,
    )
    lines += _pinned_bullet(
        "the root, beside a pinned file",
        "never relocated on their own. SQLite resolves a `-wal` or `-shm` sidecar "
        "against the exact database path, so a sidecar that moved away from its "
        "database corrupts it, and a lock belongs beside the one file it guards",
        adjacent,
    )
    lines.append("")
    return "\n".join(lines)


def write_layout_receipt(
    data_root: Path, *, machine_marker: bool = False, stamp: str | None = None
) -> bool:
    """Write :data:`RECEIPT_NAME` at *data_root*. Returns whether it landed. Never raises.

    Atomic -- a temp file beside the destination, then one ``os.replace``, the temp unlinked in a
    ``finally`` -- so a refusal leaves the data root exactly as it was. A stray temp there would
    be a name the validator does not know about.

    It must not raise: the callers run at import time inside a ``try/except``, and a home that
    cannot be repaired must not stop the CLI from starting.
    """
    root = Path(data_root)
    when = stamp if stamp is not None else datetime.now().strftime("%Y%m%d-%H%M%S")
    text = render_layout_receipt(stamp=when, machine_marker=machine_marker)
    try:
        root.mkdir(parents=True, exist_ok=True)
        handle, tmp_name = tempfile.mkstemp(dir=root, prefix=f".{RECEIPT_NAME}.", suffix=".tmp")
    except OSError:
        return False  # an unwritable or read-only data root is not a reason to raise
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, root / RECEIPT_NAME)
    except OSError:
        return False
    finally:
        with suppress(OSError):
            os.unlink(tmp_name)  # a no-op once the replace has landed
    return True


def main(argv: list[str] | None = None) -> int:
    """Entry point for `python -m hermes_cli.layout_migration` (manual repair).

    With no arguments this converges the machine root, the data root and the ACTIVE profile.
    ``--all-profiles`` does one pass per profile home instead, and does not repeat the machine
    and data passes.
    """
    parser = argparse.ArgumentParser(prog="python -m hermes_cli.layout_migration")
    parser.add_argument(
        "--all-profiles",
        action="store_true",
        help="Converge and verify EVERY profile home under the data root, instead of the active one.",
    )
    args = parser.parse_args(argv)
    if args.all_profiles:
        return _print_fleet(migrate_all_profiles())

    report = migrate_machine_root()
    exit_code = 0
    if not report.sources:
        print("hermes: single-tree layout — the machine payload is already in place")
    else:
        exit_code = max(exit_code, _print_report(report, f"hermes: machine payload now lives under {report.install_root}"))

    data = migrate_data_root()
    if data.changed or data.conflicts:
        exit_code = max(
            exit_code,
            _print_report(
                data,
                "hermes: data-root entries now live under the data root's "
                f"{'/, '.join(RELOCATED_DATA_ROOT_CATEGORIES)}/",
            ),
        )

    profile = migrate_profile_home()
    if profile.changed or profile.kept or profile.conflicts:
        exit_code = max(
            exit_code,
            _print_report(
                profile,
                "hermes: profile entries now live under the home's "
                f"{'/, '.join(RELOCATED_PROFILE_CATEGORIES)}/",
            ),
        )
    return exit_code


def _print_report(report: MigrationReport, footer: str) -> int:
    for name in sorted(report.moved):
        print(f"  ✓ moved   {name}")
    for name in sorted(report.merged):
        print(f"  ✓ merged  {name}")
    for name in sorted(report.identical):
        print(f"  · same    {name}")
    for name in sorted(report.kept):
        print(f"  · kept    {name} (not the expected shape)")
    for name in sorted(report.conflicts):
        print(f"  ! conflict {name} — left in place, resolve by hand", flush=True)
    print(footer)
    return 1 if report.conflicts else 0


def _print_fleet(results: list[tuple[Path, MigrationReport]]) -> int:
    """One table per profile: what moved, and what the validator then says about the home.

    The move and the verification are printed together on purpose: the pass's own report says what
    it did, which is not the same as proving nothing is left. A conflict is named in full and
    never resolved -- it is a question for a human, and the non-zero exit is what says so.
    """
    from hermes_home_layout_check import check_home

    if not results:
        print("hermes: no profile homes under the data root — nothing to converge")
        return 0

    header = ("profile", "moved", "merged", "identical", "kept", "conflicts", "validator")
    rows = []
    for home, report in results:
        check = check_home(layout.PROFILE, home)
        rows.append(
            (
                home.name,
                str(len(report.moved)),
                str(len(report.merged)),
                str(len(report.identical)),
                str(len(report.kept)),
                str(len(report.conflicts)),
                f"misplaced={len(check.misplaced)} undeclared={len(check.undeclared)}",
            )
        )
    widths = [max(len(cell) for cell in column) for column in zip(header, *rows)]
    print("  ".join(cell.ljust(width) for cell, width in zip(header, widths)).rstrip())
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())

    conflicted = [(home, report) for home, report in results if report.conflicts]
    for home, report in conflicted:
        for name in sorted(report.conflicts):
            print(f"  ! conflict {home.name}: {name} — left in place, resolve by hand", flush=True)

    already = [home for home, report in results if not report.changed]
    print(
        f"hermes: {len(results) - len(conflicted)}/{len(results)} profile(s) converged "
        f"({len(already)} already converged, {len(conflicted)} with conflicts)"
    )
    return 1 if conflicted else 0


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())
