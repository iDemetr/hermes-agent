"""The machine payload converges onto the install side exactly once.

Regression cover for the APP_DATA/USER_DATA split: a machine that declares
HERMES_INSTALL_DIR had its launchers, tool store and install identity written
into its user data, because the machine root followed HERMES_HOME. This module
moves them; the tests pin the merge rule (newer file wins, equal time is never
guessed), that a second run is a no-op, and that user data is left alone.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from hermes_cli.layout_migration import (
    MACHINE_PAYLOAD,
    marker_path,
    migrate_machine_root,
    read_marker,
)


def _stamp(path: Path, age_seconds: float) -> Path:
    """Write *path* with a modification time *age_seconds* in the past."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(path.name, encoding="utf-8")
    when = time.time() - age_seconds
    os.utime(path, (when, when))
    return path


@pytest.fixture
def split_install(tmp_path):
    """APP_DATA holding the code, USER_DATA holding the profile and the payload
    a pre-split layout left behind."""
    install_root = tmp_path / "appdata" / "hermes"
    data_root = tmp_path / "userdata" / "current"
    (install_root / "hermes-agent").mkdir(parents=True)
    (data_root / "profiles" / "default").mkdir(parents=True)
    return install_root, data_root


def test_payload_moves_and_user_data_stays(split_install):
    install_root, data_root = split_install
    launcher = _stamp(data_root / "bin" / "hermes.exe", 0)
    uv = _stamp(data_root / "bin" / "uv.exe", 0)
    store = _stamp(data_root / "tools" / "uv-0.12.3-win32-x64" / "uv.exe", 0)
    identity = _stamp(data_root / "install_id", 0)
    # User data that must not move: the profile tree, the shared auth store and
    # the databases the profile owns.
    config = _stamp(data_root / "profiles" / "default" / "config.yaml", 0)
    auth = _stamp(data_root / "shared" / "nous_auth.json", 0)
    kanban = _stamp(data_root / "kanban.db", 0)

    report = migrate_machine_root(install_root, data_root)

    assert not report.conflicts, report.conflicts
    assert (install_root / "bin" / "hermes.exe").is_file()
    assert (install_root / "bin" / "uv.exe").is_file()
    assert (install_root / "tools" / "uv-0.12.3-win32-x64" / "uv.exe").is_file()
    assert (install_root / "install_id").is_file()
    # The sources are drained, not copied.
    assert not (data_root / "bin").exists()
    assert not (data_root / "tools").exists()
    assert not (data_root / "install_id").exists()
    # And nothing that is user content followed them.
    for path in (config, auth, kanban):
        assert path.is_file()
    assert not (install_root / "profiles").exists()
    assert read_marker(install_root)["moved"]


def test_same_name_conflict_resolves_to_the_newer_file(split_install):
    install_root, data_root = split_install
    # The destination already holds a copy from an older installer generation.
    _stamp(install_root / "bin" / "uv.exe", age_seconds=86400)
    source = _stamp(data_root / "bin" / "uv.exe", age_seconds=60)
    untouched = _stamp(data_root / "bin" / "bu.exe", age_seconds=60)

    report = migrate_machine_root(install_root, data_root)

    assert not report.conflicts, report.conflicts
    # Newer source wins, and the destination's file is the one that went away.
    assert (install_root / "bin" / "uv.exe").read_text(encoding="utf-8") == "uv.exe"
    assert not source.exists()
    # A file with no counterpart simply moves.
    assert (install_root / "bin" / "bu.exe").is_file()
    assert not untouched.exists()


def test_equal_mtime_conflict_is_left_for_a_human(split_install):
    install_root, data_root = split_install
    destination = _stamp(install_root / "bin" / "uv.exe", age_seconds=600)
    source = _stamp(data_root / "bin" / "uv.exe", age_seconds=600)
    source.write_text("different bytes", encoding="utf-8")
    os.utime(source, (destination.stat().st_atime, destination.stat().st_mtime))

    report = migrate_machine_root(install_root, data_root)

    assert report.conflicts == [str(source)]
    # Neither side is touched: an equal-time collision is a question for the
    # user, not a coin flip.
    assert source.is_file()
    assert destination.read_text(encoding="utf-8") == "uv.exe"


def test_second_run_is_a_no_op_and_single_tree_is_untouched(split_install, tmp_path):
    install_root, data_root = split_install
    _stamp(data_root / "bin" / "hermes.exe", 0)
    _stamp(data_root / "install_id", 0)

    first = migrate_machine_root(install_root, data_root)
    assert first.changed

    second = migrate_machine_root(install_root, data_root)
    assert not second.changed
    assert not second.moved and not second.merged
    assert (install_root / "bin" / "hermes.exe").is_file()

    # A machine that never split has nothing to migrate, and must not be
    # touched at all -- this is the single-tree layout every other install uses.
    in_place = _stamp(data_root / "bin" / "bu.exe", 0)
    single = migrate_machine_root(data_root, data_root)
    assert single.sources == []
    assert not single.changed
    assert in_place.is_file()


def test_legacy_split_root_is_probed_but_only_for_a_recognizable_store(tmp_path):
    """The pre-``current`` generation kept the payload one level up, where the
    environment no longer names it. That root is adopted through a shape check
    alone -- a same-named directory that is not the pinned uv store is left be."""
    hermes_root = tmp_path / "userdata" / ".hermes"
    data_root = hermes_root / "current"
    install_root = tmp_path / "appdata" / "hermes"
    (data_root / "profiles" / "default").mkdir(parents=True)
    (install_root / "hermes-agent").mkdir(parents=True)
    store = _stamp(hermes_root / "tools" / "uv-0.12.3-win32-x64" / "uv.exe", 0)
    # A hand-made directory of the same name next to it is not ours.
    stranger = _stamp(hermes_root / "tools-extra" / "notes.txt", 0)

    report = migrate_machine_root(install_root, data_root)

    assert (install_root / "tools" / "uv-0.12.3-win32-x64" / "uv.exe").is_file()
    assert not store.exists()
    assert stranger.is_file()
    assert not (install_root / "tools-extra").exists()


def test_marker_records_the_converged_layout(split_install):
    install_root, data_root = split_install
    _stamp(data_root / "bin" / "hermes.exe", 0)

    migrate_machine_root(install_root, data_root)

    marker = json.loads(marker_path(install_root).read_text(encoding="utf-8"))
    assert marker["installRoot"] == str(install_root)
    assert marker["dataRoot"] == str(data_root)
    assert marker["conflicts"] == []


def test_two_copies_of_one_store_converge_as_a_unit_not_by_file(split_install):
    """The case this machine actually had: a store unpacked on both sides.

    A same-named tool entry is the SAME artifact in both places. Merging it file
    by file on mtime would interleave two extractions and leave a toolchain that
    looks complete and is not -- so the destination copy wins whole and the
    source is dropped. Proven on this machine, where the data root and the
    install root each held a full python-3.14.7/uv-0.12.3 store.
    """
    install_root, data_root = split_install
    for root in (install_root, data_root):
        entry = root / "tools" / "python-3.14.7+20260901-win32-x64"
        (entry / "Scripts").mkdir(parents=True)
        (entry / "python.exe").write_text("from " + ("install" if root == install_root else "data"), encoding="utf-8")
        (entry / "Scripts" / "pip.exe").write_text("pip", encoding="utf-8")
    # The stale copy carries an extra file the live one does not have. A
    # per-file merge would carry it across; a unit merge must not.
    stale_only = data_root / "tools" / "python-3.14.7+20260901-win32-x64" / "stale-only.dll"
    stale_only.write_text("stale", encoding="utf-8")

    report = migrate_machine_root(install_root, data_root)

    assert not report.conflicts, report.conflicts
    live = install_root / "tools" / "python-3.14.7+20260901-win32-x64"
    assert (live / "python.exe").read_text(encoding="utf-8") == "from install"
    assert not (live / "stale-only.dll").exists(), "a superseded store copy is not merged in"
    assert not (data_root / "tools" / "python-3.14.7+20260901-win32-x64").exists()
    # A tool only the stale copy has is still carried over -- it is not a
    # collision, just something the live store never unpacked.
    _stamp(data_root / "tools" / "ripgrep-15.2.0-win32-x64" / "rg.exe", 0)
    report = migrate_machine_root(install_root, data_root)
    assert (install_root / "tools" / "ripgrep-15.2.0-win32-x64" / "rg.exe").is_file()


def test_a_unit_merge_never_lets_a_stale_index_overwrite_a_live_one(split_install):
    """facts.json is the store's index, and it is the one file a timestamp
    merge would destroy.

    An abandoned store's index is newer than the live one precisely because it
    was written later, and it lists only what that store held. Letting it win
    on mtime drops a live ten-entry store to two, orphaning every directory it
    stops naming -- a store that looks complete and cannot resolve chromium.
    """
    install_root, data_root = split_install
    live_index = install_root / "tools" / "facts.json"
    live_index.parent.mkdir(parents=True)
    live_index.write_text(json.dumps({"packages": {n: {} for n in (
        "agent-browser", "chromium", "cua-driver", "ffmpeg", "git",
        "node", "npm", "python", "ripgrep", "uv")}}), encoding="utf-8")
    # A second, newer index that only ever knew about two of them.
    _stamp(data_root / "tools" / "facts.json", 0)
    (data_root / "tools" / "facts.json").write_text(
        json.dumps({"packages": {"python": {}, "uv": {}}}), encoding="utf-8")
    _stamp(data_root / "tools" / ".install.lock", 0)

    report = migrate_machine_root(install_root, data_root)

    assert not report.conflicts, report.conflicts
    listed = json.loads(live_index.read_text(encoding="utf-8"))["packages"]
    assert "chromium" in listed and len(listed) == 10, listed
    assert not (data_root / "tools" / "facts.json").exists(), "stale index discarded"


def test_a_locked_source_is_reported_not_passed_off_as_merged(split_install, monkeypatch):
    """A duplicate that is still on disk must not be reported as a success.

    On Windows a loaded .pyd is locked by a running process, so discarding a
    superseded store copy fails. The copy staying is fine -- the next run
    retries -- but saying "merged" while it is still there is how a half-removed
    layout goes unnoticed.
    """
    install_root, data_root = split_install
    for root in (install_root, data_root):
        (root / "tools" / "python-3.14.7+20260901-win32-x64").mkdir(parents=True)
    locked = data_root / "tools" / "python-3.14.7+20260901-win32-x64"

    import shutil as _shutil
    import hermes_cli.layout_migration as migration

    real_rmtree = _shutil.rmtree

    def refuse(path, *args, **kwargs):
        if Path(path) == locked:
            raise PermissionError(32, "The process cannot access the file")
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(migration.shutil, "rmtree", refuse)

    report = migrate_machine_root(install_root, data_root)

    assert report.conflicts, "a locked source must be reported"
    assert any("python-3.14.7" in c for c in report.conflicts), report.conflicts
    assert locked.is_dir()
    # A conflict is not a success: no marker is written and a re-run retries.
    assert not report_marker_exists(install_root)


def report_marker_exists(install_root):
    from hermes_cli.layout_migration import marker_path

    return marker_path(install_root).is_file()


def test_a_loose_bin_directory_still_merges_by_date(split_install):
    """The opposite rule, kept deliberately: bin is a directory of loose
    executables, where the same name across generations is genuinely two
    versions of one thing and the newer copy must win."""
    install_root, data_root = split_install
    _stamp(install_root / "bin" / "uv.exe", age_seconds=86400)
    _stamp(data_root / "bin" / "uv.exe", age_seconds=60)

    report = migrate_machine_root(install_root, data_root)

    assert not report.conflicts, report.conflicts
    assert (install_root / "bin" / "uv.exe").stat().st_mtime > time.time() - 600


def test_every_registered_payload_entry_is_machine_scoped():
    """Guard the registry itself: a user-content path added here would be
    relocated out of the user's home by the next update."""
    for entry in MACHINE_PAYLOAD:
        assert not entry.relpath.startswith("profiles/"), entry.relpath
        assert entry.relpath not in {"shared", "kanban.db"}, entry.relpath


def test_the_update_tail_converges_before_it_repairs_the_launchers(monkeypatch):
    """Order is the contract, not cosmetics.

    The launcher migration strips the stale PATH entry and re-stages the
    canonical launchers. If the payload converges after that, the heal has
    already written a fresh launcher into a tree the migration is about to
    merge into, and the old venv-bound copies are what the user keeps running.
    Converging first means the heal sees the relocated launchers and can
    actually replace them.
    """
    from hermes_cli import update_cmd_maint
    from hermes_cli import _install_repair

    order: list[str] = []
    monkeypatch.setattr(
        "hermes_cli.layout_migration.migrate_machine_root",
        lambda *a, **k: order.append("converge") or _report(),
    )
    monkeypatch.setattr(
        _install_repair, "migrate_windows_bin_path", lambda *a, **k: order.append("launchers")
    )
    # Everything else in the tail is a notice or an ancillary refresh; keep it
    # out of the way so the assertion is about these two steps only.
    for name in (
        "_print_fts_optimize_available_notice",
        "_print_curator_first_run_notice",
        "_print_curator_recent_run_notice",
        "_ensure_fhs_path_guard",
        "_refresh_cua_driver_after_update",
        "_install_default_tools_after_update",
        "_print_checkpoint_footprint_notice",
        "_print_plugin_compat_notice",
        "_migrate_relay_exporter_env",
    ):
        monkeypatch.setattr(update_cmd_maint, name, lambda *a, **k: None, raising=False)
    monkeypatch.setattr("hermes_cli._launchers.expose_cli", lambda *a, **k: None, raising=False)
    monkeypatch.setattr("hermes_cli.update_cmd._m", lambda: type("_M", (), {"PROJECT_ROOT": None})(), raising=False)
    monkeypatch.setattr("hermes_cli.update_cmd._print_curator_first_run_notice", lambda: None, raising=False)
    monkeypatch.setattr("hermes_cli.update_cmd._print_curator_recent_run_notice", lambda: None, raising=False)

    update_cmd_maint._print_post_update_notices_and_self_heals()

    assert order == ["converge", "launchers"]


def _report():
    from hermes_cli.layout_migration import MigrationReport

    return MigrationReport(install_root=Path("."), data_root=Path("."))
