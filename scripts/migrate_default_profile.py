#!/usr/bin/env python3
"""One-time move of the built-in ``default`` profile from the Hermes root into ``profiles/default/``.

Legacy layout: the default profile IS the Hermes root (``HERMES_HOME`` holds
``config.yaml``/``state.db``/``sessions/`` next to install infrastructure such as
``profiles/``, ``kanban.db``, ``shared/``, ``bin/``).

Target layout: the default profile lives at ``<root>/profiles/default/`` next to the
named profiles; the root keeps only shared infrastructure (``profiles/``,
``active_profile``, ``kanban.db``/``kanban/``, ``shared/``, ``shared-state.db``,
``profile-exports/``, managed ``bin/``/``node/``/``models/``/``runtimes/``).

Stdlib-only, Windows + POSIX. Idempotent and re-runnable: entries already moved are
skipped, directory pairs are merged without overwriting, file conflicts abort
fail-closed. Usage::

    python scripts/migrate_default_profile.py            # dry run, prints the plan
    python scripts/migrate_default_profile.py --apply    # backup + move + verify
    python scripts/migrate_default_profile.py --rollback # move entries back (uses the marker)

After ``--apply`` re-generate any supervisor units/tasks that pin
``HERMES_HOME=<root>`` for the default profile (systemd ``hermes-gateway*``, s6
``gateway-default``, Windows scheduled tasks): point them at
``<root>/profiles/default`` (``hermes -p default ...``).
"""

from __future__ import annotations

import argparse
import contextlib
import fnmatch
import json
import os
import shutil
import sys
import tarfile
import time
from pathlib import Path

# Identity markers proving a directory is a live profile (mirrors
# ``hermes_constants._PROFILE_IDENTITY_MARKERS`` — duplicated here so this script
# stays stdlib-only and import-free).
IDENTITY_MARKERS = ("config.yaml", ".env", "SOUL.md", "profile.yaml", "auth.json", "state.db")

# Profile-owned entries moved from the root into ``profiles/default/``.
# Everything NOT listed here stays at the root (fail closed): shared stores
# (``kanban.db``, ``kanban/``, ``shared/``, ``shared-state.db``), the profile
# registry (``profiles/``, ``active_profile``), machine-level exports
# (``profile-exports/`` -- `hermes_cli.profiles._profile_export_directory` anchors
# them to the root, so moving them would orphan every existing archive), managed
# runtimes (``bin/``, ``node/``, ``models/``, ``runtimes/``, ``node_modules/``,
# ``hermes-agent/``, ``.worktrees/``) and machine stamps.
# ``gateway-service/`` moves: every launcher under it is generated per-profile
# (`hermes_cli.gateway_windows.get_task_script_path` anchors them to the active
# HERMES_HOME), so a root copy holds the default profile's launchers.
# ``cache/`` moves except its machine-owned ``uv/`` subtree (see
# ``_MACHINE_KEPT_CACHE_SUBDIRS``): the hermes-owned uv cache is shared across
# profiles and anchored to the root by ``pm.packages.uv_cache_dir``.
MOVE_DIRS = frozenset({
    "memories", "sessions", "skills", "skins", "knowledge", "preferences",
    "plans", "workspace", "home", "scripts", "hooks", "plugins", "logs",
    "cache", "image_cache", "audio_cache", "document_cache",
    "browser_screenshots", "browser-profiles", "browser-profile",
    "sandboxes", "checkpoints", "backups", "state-snapshots", "state",
    "runtime", "lsp", "desktop", "pairing", "platforms", "pending_messages",
    "pets", "terminal-sessions", "cron", "mcp-tokens", "vault",
    "gateway-service",
    # Contract-placed category HEADS (``hermes_home_layout`` maps these into ``runtime/``).
    # Listed so a root that has NOT been through the state/runtime relocation still moves them;
    # once it has, they are inside ``state/``/``runtime/`` and arrive with their parent.
    "spawn-trees", "bot-desktop", "telemetry",
})

MOVE_FILES = frozenset({
    "config.yaml", ".env", "SOUL.md", "MEMORY.md", "USER.md", "todo.json",
    "system_prompt.md", "AGENTS.md", "CLAUDE.md", ".cursorrules",
    "desktop.json", "profile.yaml", "distribution.yaml", "auth.json",
    # ``auth.lock`` is ADJACENT to the pinned ``auth.json`` (``hermes_home_layout``'s derived
    # table), so it still lives at the profile root and still travels with the profile.
    #
    # ``.hermes-update-in-progress`` (and its ``.mutex`` sidecar) are DELIBERATELY ABSENT from this
    # table, and their placement is the DATA root: ``hermes_home_layout.DATA_ROOT_IDENTITY_FILES``
    # pins them there, which is the correction to the ``PROFILE_IDENTITY_FILES`` entry they used
    # to carry. All ten of their owners -- ``hermes_cli.update_lock.update_marker_path``,
    # ``hermes_cli.update_stage._process_home``, the Tauri installer
    # (``apps/bootstrap-installer/src-tauri/src/paths.rs`` plus twelve sites in ``update.rs``),
    # both desktop-update shims (``scripts/desktop-update/{posix.sh,windows.ps1}``), Electron's
    # ``update-marker.ts`` / ``main.ts`` / ``remote-lifecycle.ts``, and the three SSH paths
    # (``managed-ssh-update.ts``, ``windows-remote-lifecycle.ts`` x2) -- resolve the DATA root,
    # because ``$HERMES_HOME`` is read verbatim by every non-Python owner and
    # ``resolveDesktopHermesHome`` normalises a ``profiles/<name>`` home back UP to it. Listing
    # the marker here would therefore RELOCATE a data-root lock into the new profile home: the
    # Python owners would follow the move, the other nine would not, and ``hermes update`` and
    # the desktop updater would each hold "the" update lock in a different file -- exactly the
    # outcome the marker exists to prevent, and invisible in every test because the file is only
    # ever read, never written, in this script. Moving the DATA root's concurrency guard into a
    # profile home is the one entry in this script that must not be listed, whatever a stale
    # comment says about ``PROFILE_IDENTITY_FILES``.
    "auth.lock",
    "gateway_state.json", "gateway.pid", "gateway.lock",
    "cron.pid", "processes.json", "gateway-starts.log", "honcho.json",
    "channel_directory.json", "channel_aliases.json",
    "feishu_comment_pairing.json", "import-sync.json", "gateway_migration.json",
    ".skills_prompt_snapshot.json", "context_length_cache.yaml",
    "models_dev_cache.etag", "models_dev_cache.json",
    "ollama_cloud_models_cache.json", "provider_models_cache.json",
    ".no-bundled-skills",
    # The rest of the ``state``/``runtime`` root entries the contract relocates
    # (``hermes_home_layout.PROFILE_ROOT_ENTRIES``). Absent on a home that has already been
    # through the relocation, and listed here for the one that has not.
    "local-patches.stamp", "sticker_cache.json", "gateway_voice_mode.json",
    "mem0.json", ".update_check", ".hermes_history",
    ".backup.lock", ".mcp-discovery.lock", ".sync.lock",
})

# SQLite stores (+ journals/sidecars) that travel with the profile.
MOVE_GLOBS = (
    "state.db*",
    "projects.db*",
    "response_store.db*",
    "memory_store.db*",
    "verification_evidence.db*",
)

MARKER_NAME = ".migrated-from-root.json"
# Spelled here rather than imported, for the reason ``IDENTITY_MARKERS`` above is spelled: this
# script is stdlib-only and import-free by design, so it cannot ask the contract — and it no
# longer needs to. The marker is Hermes's OWN artefact and the layout deliberately does not
# manage it (``hermes_home_layout.UNMANAGED_ENTRIES``, PROFILE side), so there is no contract
# row to follow and no category it might land in. ``hermes_constants._root_is_migrated`` reads
# the ROOT spelling below, and it reads it directly rather than through
# ``get_hermes_home_path`` because it runs on the boot path where a raise is a machine that
# cannot start.
#
# The ``state/`` spelling a short-lived contract row produced is still honoured on READ, so a
# home whose marker was already relocated keeps rolling back — this script reads whichever copy
# exists and writes the root one.
MARKER_REL = MARKER_NAME
_MARKER_FALLBACK_REL = "state/.migrated-from-root.json"


def _marker_path(default_dir: Path) -> Path:
    """Where this script reads and writes the migration marker inside *default_dir*.

    Root spelling first (the one its writer and its reader both use), then the ``state/`` copy a
    home that ran the layout migration may still carry, and finally the root spelling to write.
    """
    primary = default_dir / MARKER_REL
    if primary.exists():
        return primary
    relocated = default_dir / _MARKER_FALLBACK_REL
    if relocated.exists():
        return relocated
    return primary

# Machine-owned entries that stay live at the root even when their parent moves.
# ``cache/uv`` is the hermes-owned uv cache: machine-scoped and shared across
# profiles (``pm.packages.uv_cache_dir`` anchors it to ``get_default_hermes_root()``),
# so moving it under profiles/default/ would orphan the live cache and fork a
# duplicate on next sync. Profile media under ``cache/`` (images, audio, ...) moves.
_MACHINE_KEPT_CACHE_SUBDIRS = frozenset({"uv"})


def _backup_filter_excluding_machine_cache(tarinfo):
    """tarfile filter dropping the machine-owned ``cache/uv`` subtree from backups."""
    norm = tarinfo.name.replace("\\", "/").rstrip("/")
    if norm == "cache/uv" or norm.startswith("cache/uv/"):
        return None
    return tarinfo
POINTER_NAME = "MIGRATED_TO_PROFILES_DEFAULT.md"


def platform_default_root() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "hermes"
    return Path.home() / ".hermes"


def resolve_root(explicit: str | None) -> Path:
    raw = (explicit or "").strip() or os.environ.get("HERMES_HOME", "").strip()
    return Path(raw).expanduser() if raw else platform_default_root()


def has_identity(directory: Path) -> bool:
    return any((directory / marker).is_file() or (directory / marker).is_symlink()
               for marker in IDENTITY_MARKERS)


def plan_moves(root: Path) -> tuple[list[str], list[str]]:
    """Split root entries into (move, stay). Globs apply to files/specials only."""
    move: list[str] = []
    stay: list[str] = []
    try:
        entries = sorted(p.name for p in root.iterdir())
    except OSError as exc:
        print(f"ERROR: cannot list {root}: {exc}", file=sys.stderr)
        raise SystemExit(2)
    for name in entries:
        if name in MOVE_DIRS or name in MOVE_FILES:
            move.append(name)
            continue
        if any(fnmatch.fnmatchcase(name, pat) for pat in MOVE_GLOBS):
            move.append(name)
            continue
        stay.append(name)
    return move, stay


def make_backup(root: Path, entries: list[str], dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(dest, "w:gz", format=tarfile.PAX_FORMAT) as tar:
        for name in entries:
            tar.add(root / name, arcname=name, recursive=True,
                    filter=_backup_filter_excluding_machine_cache)
    return dest


def _move_cache_preserving_machine_cache(src: Path, dst: Path) -> str:
    """Move ``cache/`` except the machine-owned ``uv/`` subtree, which stays live
    at the root. Merge without overwriting (re-run safe, same contract as move_entry)."""
    dst.mkdir(parents=True, exist_ok=True)
    for child in sorted(src.iterdir()):
        if child.name in _MACHINE_KEPT_CACHE_SUBDIRS:
            continue
        target = dst / child.name
        if target.exists() or target.is_symlink():
            continue
        shutil.move(str(child), str(target))
    leftovers = sorted(p.name for p in src.iterdir())
    if all(n in _MACHINE_KEPT_CACHE_SUBDIRS for n in leftovers):
        return "moved-partial (machine uv cache kept at root)"
    raise RuntimeError(
        f"conflict merging directory cache/: already exists at destination: {leftovers}")


def move_entry(root: Path, target: Path, name: str) -> str:
    """Move one entry; returns an action tag (moved/merged/skipped-identical)."""
    src, dst = root / name, target / name
    if name == "cache" and not src.is_symlink() and src.is_dir():
        return _move_cache_preserving_machine_cache(src, dst)
    if not src.is_symlink() and src.is_dir() and dst.is_dir():
        # Merge without overwriting (re-run safe).
        for child in sorted(src.iterdir()):
            rel = child.name
            if (dst / rel).exists() or (dst / rel).is_symlink():
                continue
            shutil.move(str(child), str(dst / rel))
        try:
            src.rmdir()  # only succeeds when fully drained
        except OSError:
            leftovers = sorted(p.name for p in src.iterdir())
            raise RuntimeError(
                f"conflict merging directory {name}/: already exists at destination: {leftovers}")
        return "merged"
    if dst.exists() or dst.is_symlink():
        if src.is_file() and dst.is_file() and src.stat().st_size == dst.stat().st_size \
                and int(src.stat().st_mtime) == int(dst.stat().st_mtime):
            try:
                src.unlink()
            except OSError:
                pass
            return "skipped-identical"
        raise RuntimeError(
            f"conflict: {name} exists both at root and in profiles/default/ — "
            "resolve manually, then re-run")
    shutil.move(str(src), str(dst))
    return "moved"


def cmd_migrate(root: Path, args) -> int:
    default_dir = root / "profiles" / "default"
    marker = _marker_path(default_dir)

    if (root / "profiles" / ".deleted" / "default").exists():
        print("ERROR: profiles/.deleted/default tombstone exists — refusing.", file=sys.stderr)
        return 2

    # Post-refactor, HERMES_HOME for the default profile IS ``<root>/profiles/default``,
    # so a bare re-run there must not treat the profile home as the root (it would nest
    # the profile one level deeper into profiles/default/profiles/default). Refuse
    # regardless of --force (which only bypasses the live gateway.pid guard).
    if root.parent.name == "profiles" and has_identity(root):
        print(f"ERROR: {root} is itself a PROFILE home (it sits under a 'profiles/' "
              "dir), not a legacy Hermes root — refusing. Point --root (or HERMES_HOME) "
              f"at the root's PARENT: {root.parent.parent}.", file=sys.stderr)
        return 2

    moves, stays = plan_moves(root)
    root_has_profile = any(n in ("config.yaml", "state.db", ".env", "auth.json", "SOUL.md")
                           for n in moves)
    target_has_identity = default_dir.is_dir() and has_identity(default_dir)

    if target_has_identity and not root_has_profile and not moves:
        print(f"Already migrated: {default_dir} holds the default profile, "
              "no profile entries left at root.")
        return 0

    print(f"Root:           {root}")
    print(f"Default target: {default_dir}")
    print(f"Move {len(moves)} entries, keep {len(stays)} at root.")
    for name in moves:
        print(f"  move: {name}")
    ambiguous = [n for n in stays if n not in
                 ("profiles", "active_profile", "active_profile.tmp")]
    _ = ambiguous  # reported via the full stay list below; no special handling
    print(f"Stay at root ({len(stays)}): {', '.join(stays)}")

    if not moves:
        print("Nothing to move.")
        return 0
    if root_has_profile is False and not target_has_identity:
        print("WARNING: no profile identity at root nor target — nothing looks like a "
              "legacy default profile. Aborting.", file=sys.stderr)
        return 2
    if (root / "gateway.pid").exists() and not args.force:
        print("ERROR: root gateway.pid exists — stop the default gateway first, or re-run "
              "with --force.", file=sys.stderr)
        return 2

    stamp = time.strftime("%Y%m%d-%H%M%S")
    # Default backup lives as a SIBLING of the root, never under it: ``backups/`` is
    # itself part of the moved set, so a tarball under root/backups/ would be
    # relocated by ``--apply`` and the recorded restore path would go stale
    # mid-migration (right when the error-path hint needs it).
    backup_arg = Path(args.backup_path) if args.backup_path else (
        root.parent / f"{root.name}-pre-default-move-{stamp}.tar.gz")
    if args.backup_path and backup_arg.resolve().is_relative_to(root.resolve()):
        print("ERROR: --backup-path must live OUTSIDE the Hermes root (its ``backups/`` "
              "dir is part of the moved set).", file=sys.stderr)
        return 2
    backup_path = backup_arg
    if not args.apply:
        print(f"\nDry run. Backup would go to: {backup_path}")
        print("Re-run with --apply to execute.")
        return 0

    print(f"\nBackup -> {backup_path}")
    make_backup(root, moves, backup_path)

    default_dir.mkdir(parents=True, exist_ok=True)
    moved: list[str] = []
    try:
        for name in moves:
            action = move_entry(root, default_dir, name)
            moved.append(name)
            print(f"  [{action}] {name}")
    except (OSError, RuntimeError) as exc:
        print(f"ERROR mid-move ({exc}). Moved so far: {moved}. "
              f"Restore from {backup_path} if needed.", file=sys.stderr)
        return 1

    # Verify: identity at target, no profile core files left at root.
    if not has_identity(default_dir):
        print(f"ERROR: {default_dir} carries no identity marker after the move "
              f"(restored nothing; backup at {backup_path}).", file=sys.stderr)
        return 1
    leftovers = [n for n in ("config.yaml", "state.db", ".env", "auth.json", "SOUL.md")
                 if (root / n).exists() or (root / n).is_symlink()]
    if leftovers:
        print(f"ERROR: profile core files still at root: {leftovers}.", file=sys.stderr)
        return 1

    marker.write_text(json.dumps({
        "moved": moved, "backup": str(backup_path), "from": str(root),
        "at": stamp, "tool": "scripts/migrate_default_profile.py",
    }, indent=2), encoding="utf-8")
    (root / POINTER_NAME).write_text(
        "# Default profile moved\n\nThe built-in `default` profile now lives in\n"
        f"`profiles/default/` (moved {stamp}, backup `{backup_path.name}`).\n\n"
        "The root holds only shared infrastructure (`profiles/`, `active_profile`,\n"
        "`kanban.db`, `shared/`, managed runtimes). Point supervisors at\n"
        "`<root>/profiles/default` (`hermes -p default ...`).\n",
        encoding="utf-8")
    print(f"\nDone. Marker: {marker}")
    print("Reminder: re-generate supervisor units/tasks pinning HERMES_HOME=<root> "
          "for the default profile (now <root>/profiles/default).")
    return 0


def cmd_rollback(root: Path, args) -> int:
    default_dir = root / "profiles" / "default"
    marker = _marker_path(default_dir)
    if not marker.is_file():
        print(f"ERROR: no marker at {marker} — nothing to roll back.", file=sys.stderr)
        return 2
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        moved = [str(n) for n in data.get("moved", [])]
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: unreadable marker ({exc}).", file=sys.stderr)
        return 2
    if not args.apply:
        print(f"Would move {len(moved)} entries back from {default_dir} to {root}:")
        for name in moved:
            print(f"  back: {name}")
        print("Re-run with --apply to execute.")
        return 0
    back: list[str] = []
    for name in moved:
        src, dst = default_dir / name, root / name
        if not src.exists() and not src.is_symlink():
            continue
        if dst.exists() or dst.is_symlink():
            print(f"  [skip-conflict] {name} (already at root)")
            continue
        shutil.move(str(src), str(dst))
        back.append(name)
        print(f"  [back] {name}")
    with contextlib.suppress(OSError):
        marker.unlink()
    print(f"Rolled back {len(back)} entries.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default="",
                        help="Hermes root (default: $HERMES_HOME or platform default)")
    parser.add_argument("--apply", action="store_true",
                        help="execute (default is dry run)")
    parser.add_argument("--force", action="store_true",
                        help="proceed even with a live root gateway.pid")
    parser.add_argument("--backup-path", default="",
                        help="backup tarball path (default: <root-name>-pre-default-move-<ts>.tar.gz "
                             "in the root's PARENT dir -- must be outside the root, which the "
                             "--apply moves under profiles/default)")
    parser.add_argument("--rollback", action="store_true",
                        help="move entries back using the migration marker")
    args = parser.parse_args(argv)
    root = resolve_root(args.root)
    if not root.is_dir():
        print(f"ERROR: root is not a directory: {root}", file=sys.stderr)
        return 2
    if args.rollback:
        return cmd_rollback(root, args)
    return cmd_migrate(root, args)


if __name__ == "__main__":
    raise SystemExit(main())
