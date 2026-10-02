"""Move the machine payload onto the install side, once, when the roots are split.

A machine that declares ``HERMES_INSTALL_DIR`` has said its user data and its
installation live in different trees. Before the install root existed, the
machine payload followed ``HERMES_HOME``, so such a machine accumulated the
launchers, the PM tool store and the install identity in its user data -- and
the two heal gates in :mod:`hermes_cli._install_repair`, which compare the
checkout's parent against that same anchor, could never match, so nothing ever
moved them back.

This module performs that move. It is deliberately narrow:

* only the entries in :data:`MACHINE_PAYLOAD` move, and only when the two roots
  actually differ -- profile data, credentials and the shared auth store are
  never touched;
* files merge by modification time, so the newer of two same-named files wins
  and an equal-time conflict is left alone for a human rather than guessed at;
* re-running is a no-op, because a drained source has nothing left to move.

The user PATH is NOT handled here. That is
:func:`hermes_cli._install_repair.migrate_windows_bin_path`'s job, and it runs
after this move so the replacement launchers are proven present before the
stale entry is dropped.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

# Written once the payload has converged, so a later run can prove the work is
# done instead of re-probing for a source that is already empty. It lives on
# the install side because that is where the payload now lives.
MARKER_NAME = ".machine-root-migrated.json"


@dataclass(frozen=True)
class PayloadEntry:
    """One machine-scoped path, relative to whichever root holds it.

    ``merge`` is the collision rule, and it is NOT uniform:

    - ``date`` merges file by file, newest wins. Right for a directory of loose
      executables (``bin``) where the same name can genuinely be two
      generations of one thing and the newer copy is the one to keep.
    - ``unit`` treats a same-named subdirectory as indivisible. Right for the
      versioned tool and dependency trees, where a same-named entry is the
      SAME artifact, already unpacked, in both places. Merging those per file
      would interleave two copies of one toolchain by timestamp and leave a
      store whose halves came from different extractions -- broken in a way no
      checksum catches. The destination copy is authoritative and the source
      copy is dropped whole.

    ``probe`` entries move only when they look like the thing they claim to be
    -- the pre-split install's own tool store, recognised by the pinned uv
    layout ``install.ps1`` writes. A probe exists because the source root of an
    older generation is not derivable from the environment (it sits above the
    data root), and guessing without a shape check could adopt a same-named
    directory that belongs to something else.
    """

    relpath: str
    merge: str = "unit"
    probe: str | None = None


# The machine side of the layout. Everything here is installed, re-downloadable
# or identity state -- never user content. `shared/` is deliberately absent:
# the shared auth store is credential state the user manages, and the data root
# remains its home.
MACHINE_PAYLOAD: tuple[PayloadEntry, ...] = (
    PayloadEntry("bin", merge="date"),
    PayloadEntry("tools"),
    PayloadEntry("installs"),
    PayloadEntry("cache/partials"),
    PayloadEntry("cache/uv"),
    PayloadEntry("install_id", merge="date"),
    PayloadEntry("spawn-ledger.json", merge="date"),
)

# The pre-split layout kept the machine payload at <data root>/../tools, because
# HERMES_HOME was once the whole tree. Only the tool store is probed there: it
# is the one entry large enough to be missed if the migration did not find it,
# and `install.ps1` gives it a recognizable shape.
LEGACY_SPLIT_PAYLOAD: tuple[PayloadEntry, ...] = (
    PayloadEntry("tools", probe="uv-store"),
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


def merge_tree(src: Path, dst: Path, *, mode: str = "unit") -> tuple[str, list[str]]:
    """Merge *src* into *dst*. Returns (action, conflicts).

    ``moved``   -- the entry itself moved (dst did not exist)
    ``merged``  -- the destination's copy won wholesale, or files were merged in
    ``conflict``-- an unresolvable collision was left in place

    ``mode="date"`` merges file by file on mtime. ``mode="unit"`` (the default,
    for versioned tool/dependency trees) does not recurse into a subdirectory
    both sides already have: the destination's copy of a same-named entry is
    the authoritative one and the source copy is removed whole. Interleaving two
    extractions of the same toolchain by timestamp would leave a store that
    looks complete and is not.
    """
    conflicts: list[str] = []
    if not src.exists() and not src.is_symlink():
        return "absent", conflicts
    if src.is_symlink() or src.is_file():
        return _merge_file(src, dst, conflicts), conflicts
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return "moved", conflicts
    for child in sorted(src.iterdir()):
        target = dst / child.name
        if mode == "unit" and target.is_dir() and not target.is_symlink() and child.is_dir():
            _discard_tree(child, conflicts)
            continue
        if mode == "unit" and target.exists() and child.is_file():
            # A unit's own files belong to the destination's copy. This matters
            # for facts.json in particular: it is the store's index, and a
            # timestamp merge would let an abandoned store's index -- newer,
            # but listing only what that store happened to hold -- overwrite a
            # live one listing ten entries, orphaning every directory it stops
            # naming. The destination is the authority, so the source file goes.
            _discard_file(child, conflicts)
            continue
        if child.is_symlink() or child.is_file():
            _merge_file(child, target, conflicts)
        else:
            _, sub = merge_tree(child, target, mode=mode)
            conflicts.extend(sub)
    try:
        src.rmdir()  # only succeeds once fully drained
    except OSError:
        pass  # leftovers stay put; the next run re-reads them
    return "merged", conflicts


def _discard_file(path: Path, conflicts: list[str]) -> None:
    """Remove a source file the destination already supersedes.

    A refusal is reported, never swallowed: on Windows a loaded ``.pyd`` is
    locked by a running process, and reporting this run as a success would hide
    a duplicate that is still on disk. It stays for the next run either way.
    """
    try:
        path.unlink()
    except OSError as exc:
        conflicts.append(f"{path} (in use: {exc.strerror or exc})")


def _discard_tree(path: Path, conflicts: list[str]) -> None:
    """Remove a source subtree the destination already supersedes, whole.

    The destination holds the same artifact, so nothing here is unique. A
    refusal is reported as a conflict rather than passed off as a merge: a
    half-removed duplicate is exactly the thing an operator needs to be told
    about, and the next run retries it once the lock is gone.
    """
    try:
        shutil.rmtree(path)
    except OSError as exc:
        conflicts.append(f"{path} (in use: {exc.strerror or exc})")


def _merge_file(src: Path, dst: Path, conflicts: list[str]) -> str:
    """Move one file onto *dst* by modification time. Never guesses."""
    if not (dst.exists() or dst.is_symlink()):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return "moved"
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

    The data root is the one the pre-split layout produced. Its parent is
    probed for the pre-``current`` generation, where HERMES_HOME was the whole
    ``.hermes`` tree; that root is not derivable from the environment, so it is
    only consulted through a shape check.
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
        _write_marker(install, report)
    return report


_PROBES = {"uv-store": _looks_like_uv_store}


def _entries_for(source: Path, sources: list[Path]) -> tuple[PayloadEntry, ...]:
    """The pre-split probe applies only to the legacy root, not the data root."""
    if len(sources) > 1 and source == sources[-1]:
        return LEGACY_SPLIT_PAYLOAD
    return MACHINE_PAYLOAD


def _write_marker(install_root: Path, report: MigrationReport) -> None:
    try:
        install_root.mkdir(parents=True, exist_ok=True)
        marker_path(install_root).write_text(
            json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        pass  # the marker is an audit aid, never a precondition


def main() -> int:
    """Entry point for `python -m hermes_cli.layout_migration` (manual repair)."""
    report = migrate_machine_root()
    if not report.sources:
        print("hermes: single-tree layout — the machine payload is already in place")
        return 0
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
    print(f"hermes: machine payload now lives under {report.install_root}")
    return 1 if report.conflicts else 0


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())
