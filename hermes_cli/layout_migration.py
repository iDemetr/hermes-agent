"""Move a Hermes home's payload from where it used to live to where the contract says.

Two relocations share this module because they share the hard part — a merge that never
guesses and a report that says what it did — while their *sources* come from two different
declarations.

**The machine payload** moves onto the install side, once, when the roots are split. A
machine that declares ``HERMES_INSTALL_DIR`` has said its user data and its installation
live in different trees. Before the install root existed, the machine payload followed
``HERMES_HOME``, so such a machine accumulated the launchers, the PM tool store and the
install identity in its user data -- and the two heal gates in
:mod:`hermes_cli._install_repair`, which compare the checkout's parent against that same
anchor, could never match, so nothing ever moved them back.

**A profile home's relocated categories** move out of the home root and under their category
directory. The list is not written here: it is read from ``hermes_home_layout.PROFILE_ROOT_ENTRIES``
(plus the derived table for the names the filesystem derives, which no literal table can hold), so
the mover cannot fall behind the contract that declares it. A reader resolves its own path through
``hermes_constants.get_hermes_home_path`` from the same table, which is what makes this safe to run
in the same commit as the repoint: a file is never in the new place while the code still looks in
the old one.

Both are deliberately narrow:

* only entries the declaration names move -- profile data, credentials and the shared auth
  store are never touched, a pinned identity file is refused outright rather than relocated
  (:func:`category_relocations`), and a name the contract declares ADJACENT is structurally
  unreachable from any relocation list (:func:`derived_relocations`);
* files merge by modification time, so the newer of two same-named files wins and an
  equal-time conflict is left alone for a human rather than guessed at; directories merge
  as a unit, because a same-named entry in both places is the same artifact already
  unpacked in both; and a derived LOCK merges destination-wins, because a date merge would
  hand a live holder a new inode under its feet;
* re-running is a no-op, because a drained source has nothing left to move. The profile
  relocation writes no marker of its own for that reason, and for a second one: a marker is
  a home-root entry, and one the contract does not declare is a violation in
  ``hermes_home_layout_check``. The drained-source probe is the marker.

The user PATH is NOT handled here. That is
:func:`hermes_cli._install_repair.migrate_windows_bin_path`'s job, and it runs
after this move so the replacement launchers are proven present before the
stale entry is dropped.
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

# Written once the payload has converged, so a later run can prove the work is
# done instead of re-probing for a source that is already empty. It lives on
# the install side because that is where the payload now lives.
MARKER_NAME = ".machine-root-migrated.json"

# The human-readable record of the same campaign, at the data root. NOT the marker
# above: ``MARKER_NAME`` is a MACHINE convergence marker -- JSON, one object, a
# boolean a later run could branch on, on the install side beside the payload it
# describes. This is the record a person reads: prose, tables, and the names that
# deliberately stayed, in Markdown, at the data root, and nothing branches on it
# ever. Declared in ``hermes_home_layout.DATA_ROOT_MARKERS`` so the validator knows
# the name rather than reporting the migration's own receipt as a regression.
RECEIPT_NAME = "MIGRATED_TO_LAYOUT_CONTRACT.md"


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
    # The two BUILD RECEIPTS. They are here rather than in ``DATA_ROOT_ENTRIES`` because they are
    # statements about the INSTALLATION: a receipt records what a build produced, the next build
    # overwrites it, and what it produced is ``apps/desktop/`` and the web bundle inside the
    # checkout — never a byte of the user's data. Keeping them in the data root inverted the
    # APP_DATA/USER_DATA split this table exists to hold, and a re-homed ``HERMES_HOME`` carried a
    # build receipt away from the artifacts it described.
    #
    # ``cache/<name>`` is the same shape as ``cache/partials`` above: the file moves from a data-root
    # source onto the install root, landing beside the install's other caches. ``merge="date"``
    # because a receipt is a loose file and the newer one is the build that actually happened —
    # the same rule ``install_id`` gets.
    #
    # No writer has to be repointed: both are written into the product's out directory by the
    # builders (``scripts/build/freshness.mjs`` publishes ``hermes-build.json``), and the only
    # Python writer this tree ever had — ``hermes_cli.main_web_build._write_web_ui_build_stamp`` —
    # is a ``stop_for_relaunch()`` shim. ``hermes_cli.gui_uninstall`` READS the desktop one, off
    # the install root. Nothing reads ``web-ui-build-stamp.json``, which is why moving it is a
    # declaration rather than a repoint.
    PayloadEntry("cache/desktop-build-stamp.json", merge="date"),
    PayloadEntry("cache/web-ui-build-stamp.json", merge="date"),
    # NOT here: ``spawn-ledger.json``. It was, with ``merge="date"``, on the strength of the
    # desktop reading it raw off the install root -- a premise that is false: the Electron
    # resolver (``apps/desktop/electron/data-paths.mjs``) normalises a profile home UP to the
    # DATA root holding it, so the desktop has always looked in the data root, never here. The
    # ledger is install-wide live-process state (``(pid, create_time)`` keyed, meaningless once
    # the holder is gone) and belongs to the data root's ``state/`` category, which relocates it
    # like every other ``state/`` entry. Carrying it here would have kept a second writer
    # producing a machine-root copy beside the data-root one: the exact two-spellings state
    # ``hermes_home_layout`` documents at ``active_profile``.
)

# The pre-split layout kept the machine payload at <data root>/../tools, because
# HERMES_HOME was once the whole tree. Only the tool store is probed there: it
# is the one entry large enough to be missed if the migration did not find it,
# and `install.ps1` gives it a recognizable shape.
LEGACY_SPLIT_PAYLOAD: tuple[PayloadEntry, ...] = (
    PayloadEntry("tools", probe="uv-store"),
)

# The names this module already moves ONTO THE INSTALL SIDE. They are read there and only
# there — `hermes_cli.install_identity.read_or_create_install_id` resolves `install_id`
# through `get_install_root_dir()` — so it is not the data root's to relocate, and
# `DATA_ROOT_ENTRIES` no longer claims a `state/` destination for it. It USED to: the two tables
# each declared a home for one name, and on a single-tree install — where the machine pass returns
# immediately because its two roots are one path — this frozenset dropped the data-side row and
# left the file at the root reported `misplaced` forever. The build receipts are here for a
# sharper reason: they have no data-root destination at all, because this contract describes the two
# HOME roots only and the install root is deliberately out of its scope. Two tables claiming one
# name is exactly the contradiction `DATA_ROOT_ENTRIES` documents at `active_profile`, and
# the machine pass is the one with a home for them. Derived from `MACHINE_PAYLOAD` rather
# than written out, so a payload entry added there is excluded here automatically instead of
# by a second list that could forget.
#
# `spawn-ledger.json` is deliberately NOT a member, where it used to be by derivation from the
# payload entry of the same name. It is not machine payload: it is install-wide live-process
# state, so its home is `state/spawn-ledger.json` on the DATA root (where every reader of it
# already resolves), and the data-root category pass moves it there. Nothing on the install side
# is left claiming it, and a copy at the install root is reported `undeclared` rather than
# preserved.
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
    # The refusals that came from the PROTECTED rules rather than from the
    # filesystem (a locked file, a live handle). They are also in ``conflicts``
    # -- the machine payload's receipt and the manual CLI both read that field
    # and both must see a refusal -- and they are here as well so a caller can
    # tell the two apart without parsing a sentence. Additive: a report that
    # never sets it reads as empty.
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
    """Merge *src* into *dst*. Returns (action, conflicts).

    ``moved``   -- the entry itself moved (dst did not exist)
    ``merged``  -- the destination's copy won wholesale, or files were merged in
    ``conflict``-- an unresolvable collision was left in place

    ``mode="date"`` merges file by file on mtime. ``mode="unit"`` (the default, for
    versioned tool/dependency trees) does not recurse into a subdirectory both sides
    already have: the destination's copy of a same-named entry is the authoritative one
    and the source copy is removed whole. Interleaving two extractions of the same
    toolchain by timestamp would leave a store that looks complete and is not.

    ``mode="destination-wins"`` extends ``unit``'s rule to a top-level FILE: the
    destination's copy is kept and the source's is dropped. This is the mode the derived
    lock relocations use, and the reason is advisory-lock semantics rather than tidiness.
    ``flock``/``msvcrt.locking`` ride the OPEN FILE DESCRIPTION, so a plain ``rename`` (what
    ``shutil.move`` is, same filesystem) keeps a live holder's exclusion intact under the new
    name -- which is why a lock with no destination can simply move. But a date merge
    unlinks the destination and renames the source into its place, producing a NEW inode
    while the holder still holds the old one: two processes then each hold "the" lock and
    neither is excluded. A lock's byte is a holder record that means nothing once its
    holder is gone, so the destination's copy is authoritative and the source copy is dropped.

    ``policy`` is the PROTECTED pass: before anything is discarded or overwritten, the
    policy decides whether these two paths may meet at all (``hermes_home_layout_safety``).
    A refusal is a conflict -- both sides stay, the reason is reported -- and never an
    exception, because a layout repair must not be able to fail a CLI start. It is None
    for the machine payload, which is install-side, holds no user content, and is
    governed by the unit rule above; a home's own categories always pass one.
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
                # The destination is empty and the source moves into it, which is the
                # one case where a unit merge recurses instead of discarding.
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
            # A unit's own files belong to the destination's copy. This matters
            # for facts.json in particular: it is the store's index, and a
            # timestamp merge would let an abandoned store's index -- newer,
            # but listing only what that store happened to hold -- overwrite a
            # live one listing ten entries, orphaning every directory it stops
            # naming. The destination is the authority, so the source file goes.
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

    The one place a plain move can fail on a healthy machine: a live process holds the source
    open, and on Windows that makes the move a ``PermissionError``. A derived lock is exactly
    that case — ``hermes_state_repair._open_lock_file`` keeps its handle for the length of a
    schema surgery — and an unhandled raise here would abort the whole pass, so the home would
    silently never be migrated. Reported as a conflict: the source stays, and the next run
    retries it once the holder is gone.
    """
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
    except OSError as exc:
        conflicts.append(f"{src} (in use: {exc.strerror or exc})")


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

    Link-aware, because the thing being discarded is a CATEGORY TREE and a
    category may be a link to a shared one: a source that is a junction has to
    have its entry removed, or the duplicate this pass is tidying away takes
    the shared ``lsp``/``pets`` tree with it.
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

    With a *policy*, the two files are only merged when the policy says they
    may meet: a protected pair that differs is a conflict, and a pair that
    holds the same bytes is settled by dropping the source copy. The decision
    is passed in when the caller already made it, so a large file is hashed
    once rather than twice.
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

    ``source`` is the CATEGORY-relative path it is loose at
    (``cache/openrouter_model_metadata.json``) and ``target`` is the contract's canonical
    destination read off the placement table (``cache/models/openrouter_model_metadata.json``).
    Both are category-relative on purpose: a home-root relocation and a grouping gather are
    different shapes of the same fact, and a reader that cannot tell them apart from the
    path is the bug this class exists to name.
    """

    subcategory: str
    name: str
    source: str
    target: str
    merge: str = "date"


# ---------------------------------------------------------------------------
# Profile side: a home-root cache entry relocates under ``cache/``
# ---------------------------------------------------------------------------

# The profile-home categories whose home-root entries move under their category directory, in the
# order the passes landed. ONE list, and the category is otherwise an argument everywhere: a second
# per-category constant (a ``STATE_CATEGORY`` beside this) would be a second home for a fact the
# placement table already carries as each row's first path segment. Adding a category here is the
# switch that says its readers are repointed.
#
# ``pending-messages`` was the one row that made that switch load-bearing rather than conventional:
# the contract declares BOTH ``Category("pending-messages")`` and the rename row
# ``pending_messages -> pending-messages``, so the row was correct and unreachable at the same
# time. This tuple is what the pass iterates, so a category missing from it is a home-root entry
# nothing can ever move -- the validator reported it as ``misplaced`` forever and every re-run was
# a no-op. The reader side was already repointed: ``gateway.shutdown_flush._canonical_flush_dir``
# resolves the contract row and writes the CATEGORY path, so nothing writes the root spelling any
# more and the only thing standing between a spooled message and its category was this list.
#
# ``skills`` is that same defect a second time, on the row the bundled-skills opt-out lives on:
# ``PROFILE_ROOT_ENTRIES`` declares ``.no-bundled-skills -> skills/.no-bundled-skills`` and every
# reader of it resolves the contract row (``tools.skills_sync._no_bundled_skills_marker``,
# ``hermes_cli.profiles.no_bundled_skills_marker_path`` — both
# ``get_hermes_home_path(..., category="skills")``, neither a joined literal), which is the
# precondition this list encodes. Without the entry the marker never left the root: the
# populated-ROOT fallback in ``get_hermes_home_path`` kept serving the opt-out, so the home looked
# healthy, while the validator reported ``misplaced`` on every run and nothing ever moved. That is
# why the list is the load-bearing half of the row and the reason a contract row alone proves
# nothing about whether the pass can reach it.
RELOCATED_PROFILE_CATEGORIES: tuple[str, ...] = (
    "cache", "state", "runtime", "logs", "backups", "pending-messages", "skills", "platforms",
)

# The declared DEFERMENT to "every placement row's category is in the tuple above", and it is
# declared rather than absent, so the reachability invariant
# (``test_every_home_root_relocation_is_reachable_by_the_pass_or_declared_exempt``) can state a rule
# instead of an observation: an unlisted category is a gap the invariant fails.
#
# Empty, and deliberately still named. ``platforms`` was the only member; its readers now resolve
# the contract row rather than joining the root spelling, which is what made the tuple entry
# possible — the entry was always the LAST step of that repointing, since without it the pass moves
# nothing while ``check_home`` reports ``misplaced`` forever. The name survives the deferral it
# recorded so the next one has a place to be declared in, rather than being rediscovered by a test
# failure.
PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS: tuple[str, ...] = ()

# The DATA-root categories this module relocates, same rule: a category is here because every
# reader of its entries was repointed at the contract path. ``state`` and ``cache`` come last
# because they are the ones a pre-update home has most of, and a category that moves a live
# SQLite file — ``kanban``, and now ``shared`` for the cross-profile room database — wants its
# companions resolved before the file does (see ``migrate_category_root``).
# ``logs`` is here for the one row that points into it: ``update_receipts`` (TD-4). The row is
# declared relocatable even though nothing writes a data-root copy today, so a stale one is
# ``misplaced`` and has to be carried by this pass; without ``logs`` in the tuple no pass asks for
# that category and the file would stay stranded. The profile tuple already walks ``logs`` for the
# same reason.
RELOCATED_DATA_ROOT_CATEGORIES: tuple[str, ...] = ("kanban", "platforms", "cache", "shared", "state", "logs")


def category_relocations(
    side: str = layout.PROFILE,
    category: str | None = None,
) -> tuple[PayloadEntry, ...]:
    """The home-root entries of *category* the contract says belong elsewhere.

    Driven from ``hermes_home_layout`` rather than written out here, because a
    hand-written copy is exactly how the reader list and the contract drifted apart in the
    first place: a table row added for a new subsystem would relocate a file on the next
    run while nothing declared that a reader existed for it, or a reader would keep looking
    at the root for an entry this list had already forgotten. One source, so neither can
    happen silently. *category* None means every entry the table relocates, which is what a
    whole-home pass wants.

    Merge mode follows the entry's *kind*, which the placement table does not record, so it
    is read off the name: an entry with no filename extension is a directory, and a
    directory is merged as a unit -- a same-named entry in both places is the same artifact
    already unpacked in both, and interleaving two copies of it by timestamp leaves a store
    that looks complete and is not. Anything with an extension is a loose file, and a
    regenerated catalog must beat a stale one, so those merge by date.

    A pinned identity file is a hard error, not a skipped row. ``config.yaml``
    and the rest are what ``_HERMES_HOME_MARKERS`` /
    ``_PROFILE_IDENTITY_MARKERS`` read to answer "is this a Hermes home" and "is this a live
    profile"; moving one makes the profile stop being listed, served and resolvable with
    ``-p``. A name cannot be both pinned and placed — ``classify``'s own docstring says so,
    and :data:`DATA_ROOT_ENTRIES` documents at ``active_profile` why — so a table that says
    both is a contradiction, and it is raised rather than resolved in favour of whichever
    table happens to be read first. The second guarantee does not need the raise:
    ``classify`` resolves identity ahead of placement, so a pinned file is unreachable
    from any category filter no matter how the table is written.

    One name class is skipped rather than raised: on the DATA side, a name
    :data:`INSTALL_ROOT_OWNED_ENTRIES` already moves onto the install root has its home there
    and none here, so relocating it from this side would give one name two homes and two
    spellings. Skipped here (not in a caller) so every list built from this function agrees.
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

    The placement table holds literal names, so it cannot list ``state.db.fts_rebuild.lock`` --
    a name the filesystem derives from a declared entry. The derived table holds the *pattern*,
    which is not a path either. This is where the two meet the disk: one ``iterdir()``, each name
    classified, and the ones the contract places under *category* returned as relocation entries.

    ADJACENT names are excluded STRUCTURALLY, not by a name list. ``classify_derived`` returns
    ``category=None`` for a name that must stay beside its base, and ``None`` is not a category
    this function was asked for, so ``state.db-wal`` cannot reach a relocation list even if the
    pattern that matches it is edited to look relocatable. That is the difference between a
    comment saying the sidecars do not move and it being impossible for them to: SQLite resolves
    ``-wal``/``-shm``/``-journal`` against the EXACT database path, and the sidecars stay
    beside the base wherever its placement row resolves, so a sidecar that moved would be a corrupted database rather than a stray file.

    Merge mode is ``destination-wins`` for every one of them, because every derived row is a
    lock: a lock guards WORK, its content is a holder record that means nothing once the holder is
    gone, and the holder created the file itself. A date merge would unlink the destination and
    rename the source over it -- a new inode, while a live holder still holds the old one, so two
    processes would each conclude they had exclusive access. When the destination already has a
    lock it is therefore the one that stays, and the source copy is dropped.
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
    """The ADJACENT derived names present at *home* — the ones this pass refused to move.

    Reported rather than silently skipped, so a run that walked past ``state.db-wal`` says so in
    its own report and a test can assert the refusal instead of inferring it from an absence.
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


# SQLite resolves a sidecar against the EXACT database path, and a cross-process lock is named
# FROM the path of the database it guards, so a companion is defined by a SUFFIX off its base
# rather than by a contract row. The data side declares no rows for its own databases' sidecars
# precisely because the relocation of the database accounts for them: they move with it.
_SQLITE_SIDECAR_SUFFIXES: tuple[str, ...] = ("-wal", "-shm", "-journal")

# The one sentence ``report.kept`` carries for an ADJACENT name, kept as a constant because the
# whole-run pass has to read the path back out of it (see ``migrate_profile_home``): a sidecar is
# refused by every category pass that does not own its base, and the run that DOES own it moves it
# with the base, so the refusal is only true until the run is assembled.
_ADJACENT_REFUSAL = " (adjacent to its base; never relocated on its own)"


def adjacent_companions(home: Path, base: str, side: str = layout.PROFILE) -> tuple[PayloadEntry, ...]:
    """The names at *home* that belong immediately beside *base*, sorted.

    ADJACENT means "stays with its base", and a base that is itself relocating changes what that
    sentence means: the companions have to end up in the base's NEW directory, or the database
    they guard moves out from under them. That is the whole failure this function exists to
    prevent, and it is silent in both directions — a lock left at the old root protects a
    database nobody opens any more, and it still reports that it holds.

    Two sources, because two derivations are load-bearing and neither is expressible as a
    ``base + prefix + * + suffix`` row: the ADJACENT rows of the derived table (a name the
    contract already declares beside *base*), and SQLite's own sidecar suffixes. Merge is
    ``destination-wins`` for all of them, for the reason ``derived_relocations`` gives: a lock's
    byte is a holder record that means nothing once its holder is gone, and a date merge would
    hand a live holder a new inode under its feet.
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

    Each action is ``(merge_tree verdict, source, destination)``, in the order they happened,
    so a caller reports exactly what moved and ``_undo_companions`` knows what to put back.

    A unit is a database and the guards derived from its path, so half of one is the failure
    this function refuses to produce, and it has to refuse it in BOTH orders: a base that moved
    with its locks left behind leaves the init and dispatch guards flocking files beside a
    database nobody opens, and both locks are advisory, so each holder would still conclude it
    had exclusive access.

    Companions move FIRST and the base LAST, and a companion that cannot move puts the whole
    unit back. The rollback is what makes the order safe rather than merely tidy: the first
    direction is recoverable because a companion that has not moved is still in place, and the
    second is recoverable because the companions are renamed back to a root they no longer
    hold. Renames only — a merge that dropped a source copy cannot be undone, so a companion
    the destination already has is left there and counts as moved, which is the same
    destination-wins rule its lock semantics call for.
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
    already gone (the destination's was authoritative) and putting it back would resurrect a
    lock that was never held. A refusal here is reported like any other move refusal, so a
    rollback that could not finish is something an operator reads about rather than a file
    quietly left under the category.
    """
    for action, src, dst in reversed(actions):
        if action != "moved":
            continue
        _move_entry(dst, src, conflicts)
    actions.clear()


def _legacy_dirs(side: str, category: str) -> tuple[tuple[str, str], ...]:
    """``(legacy_dir, canonical)`` pairs whose canonical home is under *category*.

    The legacy-alias table declares directories a reader used to open at the home root and
    now opens under a category. A POPULATED one is data the reader is still being served:
    ``get_hermes_dir`` hands back the root spelling while it holds anything, so the reader has
    not finished moving even though every writer was repointed years ago. An EMPTY one is the
    only kind left over from the days when ``hermes_cli.config`` scaffolded the legacy names
    into every fresh home, and it is exactly the stub ``get_hermes_dir``'s emptiness rule
    exists to ignore -- removing it retires the name without the reader ever noticing.

    One table, both verdicts, because they are the same question asked of the same row: what
    does this alias hold right now. Splitting them across two hand-kept lists is how a
    populated alias ends up in neither, which is the bug the populated branch below exists to
    close -- ``browser_screenshots/`` sat at a profile root, holding a real screenshot, and the
    pass reported it forever instead of moving it, because only the EMPTY case was reachable.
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

    Reuses :func:`merge_tree` and :class:`MigrationReport` rather than a second mover: the
    "never guess a collision, always say what was left behind" behaviour is the part of
    this series that was already hardened, and a second implementation of it would be the
    second thing to drift.

    Two sources, because the contract has two shapes: the literal placement rows
    (:func:`category_relocations`) and the filesystem-derived names it cannot list
    (:func:`derived_relocations`). Both end in the same :func:`merge_tree` call, so a derived
    lock is moved with the same never-guess rules as a catalog. A third shape follows from the
    same place — the entries a declared second-level grouping has to gather
    (:func:`_move_subcategory_entries`) — which is the one pass whose source is neither the
    home root nor a derived name but a loose file inside the category being relocated.

    A literal entry moves as a UNIT with the names that belong beside it
    (:func:`_move_unit`), which is what makes the data root's ``kanban.db`` safe to relocate:
    its ``.init.lock``/``.dispatch.lock`` are declared ADJACENT precisely so that they can
    never be relocated on their own, and a base that moved without them would leave the
    guards flocking a file beside a database nobody opens. A sidecar of the same database
    travels for the same reason — SQLite resolves it against the exact path.

    Idempotent by construction — an entry whose source is already drained is not a row the
    report records — and a no-op on a home that never held one. Never raises for an ordinary
    filesystem refusal: a locked or unreadable source is reported as a conflict so a
    bootstrap can log it without failing a start.

    *category* has no default, and that is the point: this pass exists to move ONE category, and
    the caller saying which one is what makes a half-migrated home reviewable.
    """
    from hermes_constants import _legacy_path_has_content, get_default_hermes_root, get_hermes_home

    if home is not None:
        base = Path(home)
    else:
        base = Path(get_default_hermes_root() if side == layout.DATA else get_hermes_home())
    # One root, not two: a relocation moves within a single home. The field names are the
    # machine root's, kept so one report shape serves both and the marker JSON does not change;
    # this pass writes no marker, so it never serialises them.
    report = MigrationReport(install_root=base, data_root=base)
    if not base.is_dir():
        return report

    # The protected rules for THIS home: what may meet what inside it. Built
    # once and handed to every merge below, so a collision is judged the same
    # way wherever in the home it is found.
    policy = safety.CollisionPolicy(home=base, side=side)

    literal = category_relocations(side, category)
    relocating = {entry.relpath for entry in literal}
    # Home-wide, not category-wide: a sidecar is declared beside its BASE, so every category pass
    # over one home reaches the same name and refuses it again. The repetition is collapsed where
    # a whole run is assembled (``_merge_category_report``); here each name is still named once.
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
            # A database is its base AND its sidecars, so the verdict is about
            # the whole unit and it is made BEFORE anything moves: a base that
            # moved while a destination WAL stayed behind is a corrupted
            # database, not a stray file.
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

    # A declared second-level grouping of THIS category, gathered from the category root. The
    # home-root pass above cannot reach these: their source is ``<home>/<category>/<name>``,
    # not ``<home>/<name>``, and their destination is two segments deep. Both are the same
    # never-guess merge, and both are markerless no-ops once drained.
    _move_subcategory_entries(base, side, report, policy=policy)

    for legacy, canonical in _legacy_dirs(side, category):
        path = base / legacy
        if not path.is_dir():
            continue
        if _legacy_path_has_content(path):
            # Still served at the root spelling by ``get_hermes_dir``'s own fallback, so the
            # reader has not converged either. MOVE it (never discard it) into the canonical
            # path: that is the only outcome after which the reader stops answering to the old
            # name, and a merge never deletes a source file the destination lacks. The unit
            # merge is the same never-guess rule the home-root rows above use -- a screenshot
            # cache unpacked in both places is one cache, not two to interleave by timestamp.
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

    :func:`category_relocations` moves a home-root entry into its category, which is the
    only place a placement row's first path segment points. An entry inside a
    ``hermes_home_layout_deep.Subcategory`` needs a second pass at a different level: it is already under
    its category and has to move from there into the grouping, and the source is
    ``<home>/<parent>/<name>`` rather than ``<home>/<name>``. Without this, declaring
    ``cache/models`` would move the five names that used to sit at the home root and leave the
    seven that used to sit loose in ``cache/`` exactly where they were -- the grouping
    declared, and empty of the files that motivated it.

    Driven from the two tables rather than written out, for the reason
    :func:`category_relocations` gives: a hand-written list is how the reader list and the
    contract came to disagree in the first place. Read the destination from the PLACEMENT
    table (``layout.classify``), never from the subcategory's own name, so a renamed entry
    (``models_dev_cache.json`` -> ``models_dev.json``) is moved to the path the contract says
    rather than to a name guessed by joining.

    Merge is ``date`` for all of them because every one is a loose file with an extension, and
    the reasoning is ``category_relocations``' own: a regenerated catalog must beat a stale
    one. ``cache/models`` also holds two DIRECTORIES in a real profile -- the npm staging
    entries ``browser-use`` and ``terminal`` are NOT among them, and the grouping holds no
    directory entries, so ``mode`` is decided from the name exactly as it is there rather
    than from a hand-written per-entry rule.

    An entry whose SOURCE already equals its TARGET is skipped, and it has to be: this pass
    exists to gather an entry loose in its parent category, and a grouping that declares a
    home-root entry it placed at the grouping's own path (``backups/checkpoints``) has nothing
    loose to gather. Handed to :func:`merge_tree` it would be handed one path twice, and
    ``target == child`` then makes the unit merge discard every entry and ``src.rmdir()``
    delete the tree -- on every CLI startup, silently.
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

    Same never-guess rules as the category pass, because it is the same
    :func:`merge_tree` and the same :class:`MigrationReport`: a collision here is a stale
    catalog against a fresh one, and an equal-time collision is left for a human rather than
    guessed at.

    Idempotent for the reason ``migrate_category_root`` is: a drained source is not a row the
    report records, so a second run says nothing. That matters more here than for a home-root
    relocation, because the loose source is a directory the code WRITES to every run -- a
    pass that kept re-reporting the same gather would be a pass nobody could turn on.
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

    One place both relocation sources ask, so a literal row and a derived pattern can never
    resolve through different rules — which is the drift this whole series is about.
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

    ``kept`` is the one field a category pass cannot scope to its own category, and the
    duplication is the arithmetic of that: the ADJACENT refusal is enumerated over the whole
    home, because the contract declares a sidecar beside its BASE and not inside a category, so
    every category pass reaches the same ``state.db-wal`` and says the same sentence about it.
    Five relocated categories, five identical lines, and a report that repeats itself is one
    nobody reads -- the repetition is an artefact of the loop nesting, not of anything on disk.

    Same line, same fact, so it is kept once and the list is left sorted: two runs over an
    unchanged home then produce byte-identical reports, which is the only way ``a > b`` in a
    diff between them means anything. The other fields are per-category facts (a placement row
    belongs to exactly one category, a derived name to the one category it is placed into), and
    a repeated entry there is a second attempt rather than a restatement, so they are extended
    as they are.
    """
    for field in ("moved", "merged", "identical", "conflicts", "blocked"):
        getattr(report, field).extend(getattr(one, field))
    report.kept.extend(line for line in one.kept if line not in report.kept)
    report.kept.sort()


def _record_refusal(report: MigrationReport, text: str) -> None:
    """Record one protected refusal in BOTH report fields.

    ``conflicts`` is the field every reader already knows -- the manual CLI
    prints it and exits non-zero on it, and a protected refusal IS a conflict
    -- so it belongs there. ``blocked`` says which refusals came from the
    protected rules rather than from the filesystem, so a caller can act on
    the two differently.
    """
    report.blocked.append(text)
    report.conflicts.append(text)


def _extend_conflicts(report: MigrationReport, conflicts: list[str]) -> None:
    """Add one merge's conflicts to the report, and split out the protected ones.

    A protected refusal is a conflict the rules made, not one the filesystem
    made, and the report says which is which: the protected ones carry the
    ``protected:`` marker, and only those land in ``blocked``.
    """
    report.conflicts.extend(conflicts)
    report.blocked.extend(line for line in conflicts if f"{safety.BLOCK_PREFIX}:" in line)


def migrate_profile_home(
    home: Path | None = None,
    *,
    categories: tuple[str, ...] = RELOCATED_PROFILE_CATEGORIES,
) -> MigrationReport:
    """Move every relocated category of one profile home, and merge the reports.

    One pass, one report: an operator reading the output of a bootstrap repair wants to know what
    the home looks like now, not one paragraph per category. A category that raises (a contract that
    pins and places the same file) stops the pass rather than being skipped -- the same refusal the
    single-category pass makes, and a partial relocation is worse than none.

    Idempotent and markerless for the reason ``migrate_category_root`` gives: a drained source has
    nothing left to move, and a marker would be a home-root entry this series' own validator
    reports as undeclared.
    """
    from hermes_constants import get_hermes_home

    base = Path(home) if home is not None else Path(get_hermes_home())
    report = MigrationReport(install_root=base, data_root=base)
    for category in categories:
        _merge_category_report(report, migrate_category_root(base, category=category))
    # A sidecar's refusal is true only if THIS RUN did not move it. A category pass cannot know:
    # the ``cache`` pass reaches ``state.db-wal`` before the ``state`` pass moves it with its base,
    # so the same run would report the path both ``kept`` and ``moved``. Collapse it once the run
    # is assembled -- the refusal line names the source path, which is what ``moved`` records.
    settled = {*report.moved, *report.merged, *report.identical}
    report.kept = [line for line in report.kept if line.removesuffix(_ADJACENT_REFUSAL) not in settled]
    report.sources.append(base)
    if report.blocked:
        # A refusal that leaves no trace is a refusal nobody learns about. The
        # journal names the paths and the reasons and nothing else, and a home
        # that has no refusals does not get a file.
        safety.write_conflict_journal(base, report.blocked)
    return report


def all_profile_homes(data_root: Path | None = None) -> list[Path]:
    """Every live profile home under the data root, in name order.

    Skips non-directories and the ``.deleted`` tombstone directory. A profile
    that is tombstoned or carries no identity marker is still returned -- the
    migration is a no-op on a drained home, and hiding a profile from the report
    would make "all five converged" unfalsifiable.

    Deliberately NOT ``hermes_cli.profiles._iter_named_profile_dirs``, and that
    difference is the point. That enumerator answers "which profiles may be
    SERVED", so it filters to valid ids, excludes ``default``, demands an identity
    marker and drops tombstoned homes -- correct for serving, wrong here: a report
    whose membership depends on the very health it is reporting can shrink to empty
    and print "all profiles converged" over nothing. This answers "which
    directories exist", and a directory that exists is reported whether or not it is
    healthy, so a machine can prove its own coverage rather than infer it.

    One ``iterdir()``, links judged the way the validator judges them
    (:func:`hermes_home_layout_check._is_directory`): a profile home that is a link
    is a home, and nothing here resolves one. ``.deleted`` is the tombstone DIRECTORY
    (``hermes_constants._DELETED_PROFILES_DIR``), holding one marker file per deleted
    profile rather than being one itself, and its name is read from that module so
    this list cannot drift into a second spelling.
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

    The twin of the validator's own rule, and it has to agree with it: ``lsp`` and
    ``pets`` are declared categories that MAY be a junction into ``<data root>/shared``
    on a real machine, so ``is_dir()`` alone would drop them on 3.11 and ``resolve()``
    would classify another tree's contents against this home. A link is a directory.
    """
    if entry.is_symlink():
        return True
    junction = getattr(entry, "is_junction", None)
    if junction is not None and junction():
        return True
    return entry.is_dir()


def migrate_all_profiles(data_root: Path | None = None) -> list[tuple[Path, MigrationReport]]:
    """Converge EVERY profile home under the data root, and report one report per home.

    :func:`migrate_profile_home` defaults to ``get_hermes_home()`` -- the ACTIVE profile.
    That made fleet coverage lazy: the other profiles on a machine converged only if
    someone happened to run ``hermes -p <name>``, and nothing recorded whether that had
    ever happened, so "all five of mine have converged" was a hope rather than a
    check. This is the check: one call, one pass per home, one report each.

    It calls the existing pass rather than reimplementing it. The never-guess merge,
    the ADJACENT refusals and the rollback that keeps a database whole with its locks
    are the whole hard part of this module, and a second implementation would be the
    second thing to drift. The only thing added here is the enumeration and the
    iteration, and neither writes anything of its own.
    """
    return [(home, migrate_profile_home(home)) for home in all_profile_homes(data_root)]


def migrate_data_root(
    root: Path | None = None,
    *,
    categories: tuple[str, ...] = RELOCATED_DATA_ROOT_CATEGORIES,
) -> MigrationReport:
    """Move the DATA root's relocated categories, and merge the reports.

    The data root's twin of :func:`migrate_profile_home`, and the same pass with ``side`` set:
    two roots hold different things, but they hold them under the same contract, so a second
    mover would be the second thing to drift. The default root is
    ``get_default_hermes_root()`` rather than the profile home, because that is the tree the
    data-side table describes.

    It runs at the same point in the start sequence as the profile pass and for the same
    reason — the readers resolve through the contract in the same commit, so a file is never
    in the new place while the code still looks in the old one — with one extra caution that
    needs no code here: the data root holds the LIVE kanban database, so a move can collide
    with a running dispatcher. That collision is a reported conflict, not an exception
    (:func:`_move_entry`), and the next start retries it, which is why a base whose companions
    could not move is left whole.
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

# What each machine-payload entry is, in one clause. The relpaths are the contract
# (``MACHINE_PAYLOAD``); this table only says what the thing is, so the receipt
# reads as a list a person can act on rather than a list of directory names. A
# relpath with no entry renders with the generic clause, so adding a payload entry
# can never make this raise.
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
    """``(category, was at the data root, lives now at)`` for every data-root relocation.

    Driven from the same two things the mover uses -- :func:`category_relocations`
    (which reads the placement table) and :data:`RELOCATED_DATA_ROOT_CATEGORIES` --
    so the receipt cannot name a move the migration does not perform, or miss one it
    does. Grouped by destination category, in the order the passes run, because a
    list in that order reads as a layout and a list sorted by name reads as an
    alphabet.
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

    A derived row whose base is a pinned file is ADJACENT by construction: the base
    is never relocated, so neither may anything that resolves against it. A derived
    row whose base the contract *does* relocate is deliberately not listed here -- its
    companions travel with the base (:func:`_move_unit`), and calling that "stayed"
    would state the opposite of what happened.
    """
    pinned = set(layout.identity_files(side))
    names: list[str] = []
    for entry in layout.derived_entries(side):
        if entry.category is not None or entry.base not in pinned:
            continue
        stem = entry.base.rsplit(".", 1)[0] if entry.replaces_suffix else entry.base
        # The ``*`` is the varying middle of the pattern, and it is only a varying
        # middle when there is one: ``state.db-wal`` is a real name, and rendering it
        # ``state.db*-wal`` would read as a glob and invite a reader to think it has
        # to go looking for siblings.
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

    ``stamp`` is the only value that legitimately varies between runs, and it is
    passed in rather than read from the clock so the rest of the document is
    byte-comparable -- which is the only property that lets a test assert the
    receipt still names what the contract names.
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

    Atomic the way the rest of this module's published state is: a temp file beside
    the destination, then one ``os.replace``. The temp is unlinked in a ``finally``,
    so a refusal leaves the data root exactly as it was -- a stray temp at the data
    root is a name the validator does not know about, which is the one thing this
    whole series must not produce.

    Never raises, and never writes a partial file, because a layout repair must not
    fail a CLI start: the caller is ``migrate_data_root`` / ``migrate_machine_root``,
    which run inside a ``try/except`` at import time precisely so a bad home cannot
    block Hermes from booting. A receipt nobody gets is a much smaller problem than a
    CLI that will not start.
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

    With no arguments this is exactly what it always was: the machine root, the
    data root and the ACTIVE profile. ``--all-profiles`` replaces that with one
    converging pass per profile home under the data root, and nothing else — the
    machine and data passes are not repeated there, because they are converged on
    any machine that got this far and a fleet report that silently re-ran them
    would report work the operator did not ask for as work the operator needed.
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
    """One table for every profile: what moved, what stayed, what the validator then says.

    The move and the verification are printed together on purpose. A per-profile
    ``misplaced``/``undeclared`` count is the only falsifiable statement about
    coverage this module can make — the pass's own report says what it did, which is
    not the same as proving nothing is left — so a report that printed only the
    former would be a claim nobody could check. And it is read from
    :func:`hermes_home_layout_check.check_home` directly rather than shelled out to
    ``scripts/check_home_layout.py``: one implementation of the judgement, and no
    second interpreter to resolve a home a fifth time.

    A conflict is named in full, once per profile, and never resolved. It is a
    question for a human — an equal-time collision on a live file — and this run has
    no business answering it on their behalf; the non-zero exit is what says so.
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
