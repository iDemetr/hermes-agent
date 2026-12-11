"""Data-only deletion separates user state from the runtime that must survive."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import stat

from hermes_home_layout_remove import is_reparse_point
from hermes_constants import get_hermes_category_path


@dataclass(frozen=True)
class DataRemovalPlan:
    home: Path
    remove: tuple[Path, ...]
    keep: tuple[Path, ...]


def plan_data_removal(home: Path, project: Path, userdata: Path | None = None) -> DataRemovalPlan:
    from hermes_constants import get_default_hermes_root, get_hermes_home_path, get_install_root_dir
    from pm.environments import base_venv, installs_root, store_root
    from hermes_cli.steward import is_bundled_payload
    from tools.checkpoint_pruning import store_lock_path

    home = home.resolve()
    if home == Path(home.anchor) or home == Path.home().resolve():
        raise ValueError(f"refusing to erase an entire filesystem or user home: {home}")

    machine = get_default_hermes_root(home=home).resolve()
    install = Path(get_install_root_dir()).resolve()
    protected = {
        project.resolve(), base_venv(project).resolve(), store_root(project).resolve(),
        installs_root().resolve(), machine / "tools", machine / "bin", machine / "cache",
        install / "tools", install / "bin", install / "cache",
        install / "install_id",
        # The spawn ledger, at the ONLY place it lives: the data root's ``state`` category
        # (``hermes_home_layout.DATA_ROOT_ENTRIES`` ->
        # ``state/spawn-ledger.json``), the same path
        # ``hermes_cli.process_identity._ledger_path`` resolves. Joined off the resolved data root
        # rather than through ``get_data_root_path``, because that helper honours the
        # root-while-populated legacy spelling and a guard is a KEEP set: listing a path this
        # module never deletes is a guard that never fires, which is the failure the old
        # install-root and bare-data-root entries had (neither name is written anywhere).
        #
        # What it protects is the same class of thing as the three locks below it: live
        # cross-process state. The ledger is the updater's evidence for which backends are still
        # alive (``ledger_entries`` -> ``_ledger_reapable_backend_pids``) and the desktop's
        # attach-first discovery, so deleting it under a running serve leaves ``hermes update``
        # unable to PROVE an orphan and lets a stale backend survive a sweep.
        machine / "state" / "spawn-ledger.json",
        get_hermes_home_path("gateway.lock", category="runtime", home=home),
        get_hermes_home_path(".backup.lock", category="runtime", home=home),
        get_hermes_category_path("runtime", home=home) / "active_sessions.lock", get_hermes_category_path("cron", home=home) / ".tick.lock",
        store_lock_path(get_hermes_home_path("checkpoints", category="backups", home=home)),
    }
    if home == machine:
        protected.add(machine / "profiles")
    if is_bundled_payload(project):
        from hermes_cli.bundled_app import NotBundledApp, resolve_bundle_layout

        try:
            protected.add(resolve_bundle_layout(project).app_root)
        except NotBundledApp as exc:
            raise ValueError(str(exc)) from exc
    # The canonical source installation may coexist with the invoking package.
    canonical = home / "hermes-agent"
    if (canonical / "hermes_cli" / "__init__.py").is_file():
        protected.add(canonical)
    remove: list[Path] = []
    keep: set[Path] = set()

    def visit(path: Path) -> None:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return
        resolved = path.resolve()
        if any(path == root or resolved == root or path.is_relative_to(root) for root in protected):
            keep.add(path)
        elif is_reparse_point(path):
            remove.append(path)  # Remove the directory entry, never its target.
        elif any(root.is_relative_to(path) for root in protected):
            if stat.S_ISDIR(mode):
                for child in sorted(path.iterdir()):
                    visit(child)
            else:
                keep.add(path)
        else:
            remove.append(path)

    if home.is_dir():
        for child in sorted(home.iterdir()):
            visit(child)
    if home != machine:
        userdata = None  # Desktop preferences belong to the app, not a named profile.
    if userdata is not None and not userdata.resolve().is_relative_to(home):
        if userdata.resolve() == Path.home().resolve() or home.is_relative_to(userdata.resolve()):
            raise ValueError(f"desktop data directory must not contain the Hermes or user home: {userdata}")
        visit(userdata.parent.resolve() / userdata.name)
    return DataRemovalPlan(home, tuple(remove), tuple(sorted(keep)))


def remove_data(plan: DataRemovalPlan) -> tuple[list[Path], list[tuple[Path, str]]]:
    from hermes_home_layout_remove import remove_tree_unless_link

    removed: list[Path] = []
    failed: list[tuple[Path, str]] = []
    for path in plan.remove:
        try:
            if path.parent.resolve() != path.parent:
                raise OSError("parent directory changed after confirmation; refusing to follow a link")
            # One call, one rule: a symlink is unlinked, a junction is rmdir'd, and only a real
            # directory is recursed into. ``plan_data_removal`` already put links in ``remove``
            # rather than ``keep``; this is the other half of the same promise, and the two
            # staying in one helper is what stops a link silently becoming a tree walk.
            remove_tree_unless_link(path)
            removed.append(path)
        except FileNotFoundError:
            continue
        except OSError as exc:
            failed.append((path, str(exc)))
    return removed, failed
