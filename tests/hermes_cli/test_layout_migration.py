"""The machine payload converges onto the install side exactly once.

The merge rule is newer file wins, an equal mtime is never guessed, a second run
is a no-op, and user data is left alone.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path, PurePosixPath

import pytest

from hermes_cli.layout_migration import (
    MACHINE_PAYLOAD,
    all_profile_homes,
    marker_path,
    migrate_all_profiles,
    migrate_category_root,
    migrate_data_root,
    migrate_machine_root,
    migrate_profile_home,
    read_marker,
)
from hermes_constants import get_hermes_home_path

PLATFORMS = "platforms"


def _stamp(path: Path, age_seconds: float) -> Path:
    """Write *path* with a modification time *age_seconds* in the past."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(path.name, encoding="utf-8")
    when = time.time() - age_seconds
    os.utime(path, (when, when))
    return path


@pytest.fixture
def split_install(tmp_path):
    install_root = tmp_path / "appdata" / "hermes"
    data_root = tmp_path / "userdata" / "current"
    (install_root / "hermes-agent").mkdir(parents=True)
    (data_root / "profiles" / "default").mkdir(parents=True)
    return install_root, data_root


def test_payload_moves_and_user_data_stays(split_install):
    install_root, data_root = split_install
    _stamp(data_root / "bin" / "hermes.exe", 0)
    _stamp(data_root / "bin" / "uv.exe", 0)
    _stamp(data_root / "tools" / "uv-0.12.3-win32-x64" / "uv.exe", 0)
    _stamp(data_root / "install_id", 0)
    config = _stamp(data_root / "profiles" / "default" / "config.yaml", 0)
    auth = _stamp(data_root / "shared" / "nous_auth.json", 0)
    kanban = _stamp(data_root / "kanban.db", 0)

    report = migrate_machine_root(install_root, data_root)

    assert not report.conflicts, report.conflicts
    assert (install_root / "bin" / "hermes.exe").is_file()
    assert (install_root / "bin" / "uv.exe").is_file()
    assert (install_root / "tools" / "uv-0.12.3-win32-x64" / "uv.exe").is_file()
    assert (install_root / "install_id").is_file()
    assert not (data_root / "bin").exists()
    assert not (data_root / "tools").exists()
    assert not (data_root / "install_id").exists()
    for path in (config, auth, kanban):
        assert path.is_file()
    assert not (install_root / "profiles").exists()
    assert read_marker(install_root)["moved"]


def test_same_name_conflict_resolves_to_the_newer_file(split_install):
    install_root, data_root = split_install
    _stamp(install_root / "bin" / "uv.exe", age_seconds=86400)
    source = _stamp(data_root / "bin" / "uv.exe", age_seconds=60)
    untouched = _stamp(data_root / "bin" / "bu.exe", age_seconds=60)

    report = migrate_machine_root(install_root, data_root)

    assert not report.conflicts, report.conflicts
    assert (install_root / "bin" / "uv.exe").read_text(encoding="utf-8") == "uv.exe"
    assert not source.exists()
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

    in_place = _stamp(data_root / "bin" / "bu.exe", 0)
    single = migrate_machine_root(data_root, data_root)
    assert single.sources == []
    assert not single.changed
    assert in_place.is_file()


def test_legacy_split_root_is_probed_but_only_for_a_recognizable_store(tmp_path):
    """The pre-``current`` root one level up is adopted by a shape check alone."""
    hermes_root = tmp_path / "userdata" / ".hermes"
    data_root = hermes_root / "current"
    install_root = tmp_path / "appdata" / "hermes"
    (data_root / "profiles" / "default").mkdir(parents=True)
    (install_root / "hermes-agent").mkdir(parents=True)
    store = _stamp(hermes_root / "tools" / "uv-0.12.3-win32-x64" / "uv.exe", 0)
    stranger = _stamp(hermes_root / "tools-extra" / "notes.txt", 0)

    migrate_machine_root(install_root, data_root)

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
    """Two unpacked copies of one store converge as a unit, not file by file."""
    install_root, data_root = split_install
    for root in (install_root, data_root):
        entry = root / "tools" / "python-3.14.7+20260901-win32-x64"
        (entry / "Scripts").mkdir(parents=True)
        (entry / "python.exe").write_text("from " + ("install" if root == install_root else "data"), encoding="utf-8")
        (entry / "Scripts" / "pip.exe").write_text("pip", encoding="utf-8")
    stale_only = data_root / "tools" / "python-3.14.7+20260901-win32-x64" / "stale-only.dll"
    stale_only.write_text("stale", encoding="utf-8")

    report = migrate_machine_root(install_root, data_root)

    assert not report.conflicts, report.conflicts
    live = install_root / "tools" / "python-3.14.7+20260901-win32-x64"
    assert (live / "python.exe").read_text(encoding="utf-8") == "from install"
    assert not (live / "stale-only.dll").exists(), "a superseded store copy is not merged in"
    assert not (data_root / "tools" / "python-3.14.7+20260901-win32-x64").exists()
    _stamp(data_root / "tools" / "ripgrep-15.2.0-win32-x64" / "rg.exe", 0)
    report = migrate_machine_root(install_root, data_root)
    assert (install_root / "tools" / "ripgrep-15.2.0-win32-x64" / "rg.exe").is_file()


def test_a_unit_merge_never_lets_a_stale_index_overwrite_a_live_one(split_install):
    """The store's ``facts.json`` index never loses to a newer copy from an abandoned store."""
    install_root, data_root = split_install
    live_index = install_root / "tools" / "facts.json"
    live_index.parent.mkdir(parents=True)
    live_index.write_text(json.dumps({"packages": {n: {} for n in (
        "agent-browser", "chromium", "cua-driver", "ffmpeg", "git",
        "node", "npm", "python", "ripgrep", "uv")}}), encoding="utf-8")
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
    """A duplicate still on disk because Windows locks a loaded .pyd is reported, not merged."""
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
    assert not report_marker_exists(install_root)


def report_marker_exists(install_root):
    from hermes_cli.layout_migration import marker_path

    return marker_path(install_root).is_file()


def test_a_loose_bin_directory_still_merges_by_date(split_install):
    """``bin`` holds loose executables, so a same name across generations merges by date."""
    install_root, data_root = split_install
    _stamp(install_root / "bin" / "uv.exe", age_seconds=86400)
    _stamp(data_root / "bin" / "uv.exe", age_seconds=60)

    report = migrate_machine_root(install_root, data_root)

    assert not report.conflicts, report.conflicts
    assert (install_root / "bin" / "uv.exe").stat().st_mtime > time.time() - 600


def test_every_registered_payload_entry_is_machine_scoped():
    """A user-content path in ``MACHINE_PAYLOAD`` would be relocated out of the user's home."""
    for entry in MACHINE_PAYLOAD:
        assert not entry.relpath.startswith("profiles/"), entry.relpath
        assert entry.relpath not in {"shared", "kanban.db"}, entry.relpath


def test_the_update_tail_converges_before_it_repairs_the_launchers(monkeypatch):
    """The payload converges before the launcher heal, which would otherwise
    re-stage a launcher into the tree being merged."""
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


def test_a_refused_adjacent_name_is_reported_once_per_run_not_once_per_category(tmp_path):
    """A refused adjacent name is reported once per run, in a stable order."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "state.db").write_bytes(b"")
    (home / "auth.json").write_text("{}", encoding="utf-8")
    for name in ("auth.lock", "state.db-shm", "state.db-wal"):
        (home / name).write_bytes(b"")
    categories = ("cache", "runtime")

    report = migrate_profile_home(home, categories=categories)

    assert report.kept == [
        f"{home / name} (adjacent to its base; never relocated on its own)"
        for name in ("auth.lock", "state.db-shm", "state.db-wal")
    ], report.kept
    assert (home / "state.db").is_file(), "a category this run does not walk leaves its base alone"
    second = migrate_profile_home(home, categories=categories)
    assert second.kept == report.kept, "an unchanged home must produce an identical report"


def test_a_sidecar_whose_base_moves_is_not_reported_as_kept(tmp_path):
    """A sidecar whose base the run moves is not also reported as kept."""
    home = tmp_path / "home"
    home.mkdir()
    for name in ("state.db", "state.db-shm", "state.db-wal"):
        (home / name).write_bytes(b"")

    report = migrate_profile_home(home, categories=("cache", "state"))

    assert report.kept == [], report.kept
    assert not (home / "state.db").exists()
    assert (home / "state" / "state.db").is_file()
    assert (home / "state" / "state.db-wal").is_file()


def test_a_lock_travelling_with_its_base_is_not_reported_as_refused(tmp_path):
    """A lock that moves WITH its base is never reported as refused."""
    root = tmp_path / "data"
    root.mkdir()
    (root / "kanban.db").write_bytes(b"sqlite")
    (root / "kanban.db.init.lock").write_bytes(b"")
    (root / "auth.json").write_text("{}", encoding="utf-8")
    (root / "auth.lock").write_bytes(b"")

    report = migrate_data_root(root, categories=("kanban", "state", "cache"))

    assert (root / "kanban" / "kanban.db").is_file()
    assert (root / "kanban" / "kanban.db.init.lock").is_file()
    assert [line for line in report.kept if "kanban.db" in line] == [], report.kept
    assert [line for line in report.kept if "auth.lock" in line] == [
        f"{root / 'auth.lock'} (adjacent to its base; never relocated on its own)"
    ], report.kept


def test_a_populated_snapshot_tree_is_kept_and_the_backups_merge_is_refused(tmp_path):
    """A non-empty user directory collision keeps both sides and blocks."""
    from hermes_home_layout import PROFILE
    from hermes_home_layout_check import check_home

    home = tmp_path / "home"
    source = home / "state-snapshots"
    kept = home / "backups"
    for name, label in (("20260814-203829", "pre-update"), ("20260901-040000", "manual")):
        snapshot = source / name
        snapshot.mkdir(parents=True)
        (snapshot / "state.db").write_bytes(name.encode("utf-8"))
        (snapshot / "manifest.json").write_text(
            f'{{"id": "{name}", "label": "{label}"}}', encoding="utf-8"
        )
    _stamp(kept / "pre-update-2026-08-14-063400.zip", 0)
    merged = kept / "20260901-040000"
    merged.mkdir(parents=True)
    (merged / "state.db").write_bytes(b"destination copy")

    report = migrate_profile_home(home, categories=("backups",))

    assert (source / "20260814-203829" / "state.db").read_bytes() == b"20260814-203829"
    assert (source / "20260901-040000" / "manifest.json").is_file()
    assert (kept / "pre-update-2026-08-14-063400.zip").is_file()
    assert (merged / "state.db").read_bytes() == b"destination copy"
    assert not (kept / "20260814-203829").exists(), "nothing was carried over either"
    assert report.blocked, report.conflicts
    assert any(str(source) in line for line in report.conflicts), report.conflicts

    second = migrate_profile_home(home, categories=("backups",))
    assert second.changed is False, second.as_dict()
    assert second.conflicts == report.conflicts, "an unchanged home reports the same refusal"
    assert (source / "20260814-203829" / "state.db").is_file(), "a refused source is never re-touched"

    unmigrated = tmp_path / "not-migrated"
    _stamp(unmigrated / "state-snapshots" / "x" / "state.db", 0)
    report_2 = check_home(PROFILE, unmigrated)
    assert [(m.name, m.reason, m.belongs) for m in report_2.misplaced] == [
        ("state-snapshots", "relocated", "backups")
    ], report_2.misplaced


def test_the_checkpoint_store_converges_into_backups_and_is_idempotent(tmp_path):
    """A populated ``checkpoints/`` moves under ``backups/`` whole, and an empty
    root stub does not shadow it."""
    from hermes_home_layout import PROFILE
    from hermes_constants import get_hermes_home_path
    from hermes_home_layout_check import check_home

    home = tmp_path / "home"
    source = home / "checkpoints"
    for rel, body in (
        ("store/HEAD", "ref: refs/hermes/abc\n"),
        ("store/refs/hermes/abc", "0" * 40),
        ("store/objects/aa/bb", "blob"),
        (".last_prune", "1700000000"),
        ("legacy-20200101-000000/blob", "x" * 32),
    ):
        (source / rel).parent.mkdir(parents=True, exist_ok=True)
        (source / rel).write_text(body, encoding="utf-8")

    report = migrate_profile_home(home, categories=("backups",))

    destination = home / "backups" / "checkpoints"
    assert (destination / "store" / "HEAD").read_text(encoding="utf-8") == "ref: refs/hermes/abc\n"
    assert (destination / "store" / "objects" / "aa" / "bb").is_file(), (
        "the object store has to travel as one unit; a file-by-file move loses the tree"
    )
    assert (destination / ".last_prune").is_file()
    assert (destination / "legacy-20200101-000000" / "blob").is_file()
    assert not source.exists(), "the root spelling must be drained, not left as a stub"
    assert not report.conflicts, report.conflicts

    second = migrate_profile_home(home, categories=("backups",))
    assert second.changed is False and second.conflicts == [], second.as_dict()
    assert (destination / "store" / "HEAD").is_file(), "a drained source is never re-touched"

    stub_home = tmp_path / "stub-home"
    (stub_home / "checkpoints").mkdir(parents=True)
    migrated = stub_home / "backups" / "checkpoints" / "store"
    migrated.mkdir(parents=True)
    (migrated / "HEAD").write_text("ref: refs/hermes/def\n", encoding="utf-8")

    migrate_profile_home(stub_home, categories=("backups",))

    assert (migrated / "HEAD").is_file(), "an empty root stub must not shadow the real store"
    assert get_hermes_home_path("checkpoints", category="backups", home=stub_home) == (
        stub_home / "backups" / "checkpoints"
    ), "the reader followed the empty stub instead of the contract path"

    unmigrated = tmp_path / "not-migrated"
    _stamp(unmigrated / "checkpoints" / "store" / "HEAD", 0)
    misplaced = check_home(PROFILE, unmigrated).misplaced
    assert [(m.name, m.reason, m.belongs, m.grouping) for m in misplaced] == [
        ("checkpoints", "relocated", "backups/checkpoints", "backups/checkpoints")
    ], misplaced


def test_a_subcategory_whose_source_equals_its_target_does_not_delete_the_tree(tmp_path):
    """A subcategory whose source equals its target is never merged into itself, which
    would delete a converged store on every startup."""
    home = tmp_path / "home"
    store = home / "backups" / "checkpoints"
    for rel, body in (
        ("store/HEAD", "ref: refs/hermes/abc\n"),
        ("store/refs/hermes/abc", "0" * 40),
        ("store/objects/aa/bb", "blob"),
        (".last_prune", "1700000000"),
    ):
        (store / rel).parent.mkdir(parents=True, exist_ok=True)
        (store / rel).write_text(body, encoding="utf-8")

    for category in ("cache", "state", "runtime", "logs", "backups", "pending-messages"):
        migrate_category_root(home, category=category)

    assert (store / "store" / "HEAD").is_file(), "the migration deleted a converged store"
    assert (store / "store" / "objects" / "aa" / "bb").is_file()
    assert (store / ".last_prune").is_file()
    assert store.is_dir(), "the checkpoint base itself was removed"

    from hermes_home_layout import PROFILE
    from hermes_cli.layout_migration import subcategory_relocations

    for group in subcategory_relocations(PROFILE):
        for entry in group:
            assert entry.source != entry.target, (
                f"{entry.name!r} would be merged into itself and discarded: "
                f"source={entry.source!r} target={entry.target!r} merge={entry.merge!r}"
            )


def _profiles_root(tmp_path):
    """A data root holding three profile homes, plus the debris a real one accumulates."""
    data_root = tmp_path / "userdata" / "current"
    for name in ("creator", "default", "job-hunter"):
        home = data_root / "profiles" / name
        home.mkdir(parents=True)
        (home / "config.yaml").write_text("model: x\n", encoding="utf-8")
    tombstoned = data_root / "profiles" / ".deleted"
    tombstoned.mkdir()
    (tombstoned / "retired").write_text("deleted\n", encoding="utf-8")
    (data_root / "profiles" / "README.txt").write_text("not a profile\n", encoding="utf-8")
    return data_root


def test_all_profile_homes_returns_real_directories_in_name_order(tmp_path):
    """Membership is which directories exist, not which profiles are healthy."""
    data_root = _profiles_root(tmp_path)

    found = all_profile_homes(data_root)

    assert found == [data_root / "profiles" / name for name in ("creator", "default", "job-hunter")], found
    assert [home.name for home in found] == sorted(home.name for home in found)
    assert not any(home.name == ".deleted" for home in found), "the tombstone dir is not a profile"
    assert not any(home.name == "README.txt" for home in found), "a stray file is not a profile home"


def test_all_profile_homes_is_empty_rather_than_raising_without_a_profiles_tree(tmp_path):
    assert all_profile_homes(tmp_path / "nowhere") == []


def test_migrate_all_profiles_converges_every_home_it_returns_one_report_each_in_order(tmp_path):
    from hermes_home_layout_check import check_home
    import hermes_home_layout as layout

    data_root = _profiles_root(tmp_path)
    homes = all_profile_homes(data_root)
    for home in homes:
        _stamp(home / "state-snapshots" / "20260901-040000" / "state.db", 0)
        _stamp(home / "state.db", 0)
        _stamp(home / ".env", 0)

    results = migrate_all_profiles(data_root)

    assert [home for home, _ in results] == homes, "one pair per enumerated home, in order"
    assert len(results) == len(homes) and len({id(r) for _, r in results}) == len(results), (
        "each home gets its OWN report; a shared one would collapse five homes into one"
    )
    for home, report in results:
        assert not report.conflicts, (home, report.conflicts)
        assert not (home / "state-snapshots").exists(), home
        assert (home / "backups" / "20260901-040000" / "state.db").is_file(), home
        assert (home / "state" / "state.db").is_file(), home
        assert (home / "state" / ".env").is_file(), home
        check = check_home(layout.PROFILE, home)
        assert not check.misplaced, (home, check.misplaced)
        assert not check.undeclared, (home, check.undeclared)


def test_a_second_fleet_call_is_a_no_op_for_every_profile(tmp_path):
    """Running the fleet twice converges nothing the second time."""
    data_root = _profiles_root(tmp_path)
    for home in all_profile_homes(data_root):
        _stamp(home / "state-snapshots" / "20260901-040000" / "state.db", 0)

    first = migrate_all_profiles(data_root)
    assert any(report.changed for _, report in first), "the first call has work to do"

    second = migrate_all_profiles(data_root)

    for (home, report), (again, same) in zip(first, second):
        assert again == home
        assert not report.conflicts and not same.conflicts, (home, same.conflicts)
        assert not same.changed, (home, same.as_dict())
        assert not (home / "state-snapshots").exists(), "a drained source is never re-touched"


def test_the_fleet_report_distinguishes_a_profile_that_moved_from_one_already_converged(tmp_path):
    """``MigrationReport.changed`` tells a profile that moved from one already converged."""
    data_root = _profiles_root(tmp_path)
    busy, quiet = all_profile_homes(data_root)[0], all_profile_homes(data_root)[1]
    _stamp(busy / "state-snapshots" / "20260901-040000" / "state.db", 0)

    results = dict((home, report) for home, report in migrate_all_profiles(data_root))

    assert results[busy].changed and results[busy].moved, "the busy profile reports what it moved"
    assert not results[quiet].changed, "a home with nothing to move reports nothing"
    assert results[quiet].conflicts == [], "no conflict is not a failure"

    assert all(not report.changed for _, report in migrate_all_profiles(data_root))


def test_a_conflict_in_one_profile_does_not_stop_the_others_and_is_still_reported(tmp_path):
    """An unresolvable collision blocks one profile and does not stop the others."""
    data_root = _profiles_root(tmp_path)
    homes = all_profile_homes(data_root)
    blocked, after = homes[0], homes[-1]
    source = _stamp(blocked / "state.db", 0)
    destination = _stamp(blocked / "state" / "state.db", 0)
    destination.write_text("the other copy", encoding="utf-8")
    os.utime(source, (destination.stat().st_atime, destination.stat().st_mtime))
    for home in (homes[1], after):
        _stamp(home / "state-snapshots" / "20260901-040000" / "state.db", 0)

    results = migrate_all_profiles(data_root)

    by_home = dict(results)
    assert any(
        str(source) in line for line in by_home[blocked].conflicts
    ), by_home[blocked].conflicts
    assert source.is_file() and destination.is_file(), "neither side of a conflict is touched"
    for home in (homes[1], after):
        assert by_home[home].moved, (home, by_home[home].as_dict())
        assert (home / "backups" / "20260901-040000" / "state.db").is_file(), home
    assert [home for home, _ in results] == homes, "every home is still reported, conflict or not"


def test_the_fleet_entry_point_exits_non_zero_on_any_conflict_and_stays_profile_only(
    tmp_path, monkeypatch, capsys
):
    """``--all-profiles`` converges profiles only and exits non-zero on any conflict."""
    from hermes_cli import layout_migration

    data_root = _profiles_root(tmp_path)
    blocked = all_profile_homes(data_root)[0]
    source = _stamp(blocked / "state.db", 0)
    destination = _stamp(blocked / "state" / "state.db", 0)
    destination.write_text("the other copy", encoding="utf-8")
    os.utime(source, (destination.stat().st_atime, destination.stat().st_mtime))

    ran: list[str] = []
    monkeypatch.setattr(
        layout_migration, "migrate_machine_root", lambda *a, **k: ran.append("machine") or _report()
    )
    monkeypatch.setattr(
        layout_migration, "migrate_data_root", lambda *a, **k: ran.append("data") or _report()
    )
    monkeypatch.setattr(
        layout_migration,
        "migrate_all_profiles",
        lambda *a, **k: [(blocked, layout_migration.MigrationReport(
            install_root=blocked, data_root=blocked, conflicts=[str(source)]))],
    )

    code = layout_migration.main(["--all-profiles"])

    out = capsys.readouterr().out
    assert code == 1, "a conflict anywhere in the fleet must fail the command"
    assert ran == [], f"--all-profiles must not run the machine or data passes: {ran}"
    assert str(source) in out, "the conflict is named in full, not summarised away"
    assert all(name in out for name in ("profile", "conflicts", "misplaced=", "undeclared=")), out


def test_the_zero_argument_entry_point_still_converges_the_active_profile_only(tmp_path, monkeypatch):
    """No flag keeps converging the machine root, the data root and the ACTIVE profile."""
    from hermes_cli import layout_migration

    data_root = _profiles_root(tmp_path)
    active = tmp_path / "active"
    active.mkdir()
    _stamp(active / "state-snapshots" / "x" / "state.db", 0)
    every = all_profile_homes(data_root)
    _stamp(every[0] / "state-snapshots" / "untouched" / "state.db", 0)

    seen: list[Path] = []
    monkeypatch.setattr(
        layout_migration, "migrate_machine_root", lambda *a, **k: _report()
    )
    monkeypatch.setattr(layout_migration, "migrate_data_root", lambda *a, **k: _report())
    monkeypatch.setattr(
        layout_migration,
        "migrate_profile_home",
        lambda home=None, **k: seen.append(home) or _report(),
    )
    monkeypatch.setattr("sys.argv", ["python -m hermes_cli.layout_migration"])

    layout_migration.main()

    assert seen == [None], "home=None means get_hermes_home(): the active profile, exactly as before"
    assert (every[0] / "state-snapshots").is_dir(), "no flag means no other profile is walked"


def test_the_shared_category_junctions_are_never_relocation_targets(tmp_path):
    """``lsp`` and ``pets`` are junctions to the shared root, and never a relocation source."""
    from hermes_cli.layout_migration import RELOCATED_PROFILE_CATEGORIES, category_relocations

    shared = tmp_path / "shared"
    home = tmp_path / "profiles" / "coder"
    home.mkdir(parents=True)
    (home / "config.yaml").write_text("model: x\n", encoding="utf-8")
    for name in ("lsp", "pets"):
        (shared / name).mkdir(parents=True)
        (shared / name / "payload").write_text("shared\n", encoding="utf-8")

    sources = [
        entry.relpath
        for category in RELOCATED_PROFILE_CATEGORIES
        for entry in category_relocations("profile", category)
    ]

    assert not {"lsp", "pets"} & set(sources), f"a junction must never be a relocation source: {sources}"
    report = migrate_profile_home(home)
    assert not any(name in line for line in report.conflicts for name in ("lsp", "pets")), report.conflicts
    assert not any(name in line for line in report.kept for name in ("lsp", "pets")), report.kept


def test_the_pending_messages_category_is_reachable_by_the_pass(tmp_path):
    """A spool file stranded at the profile root reaches its category."""
    home = tmp_path / "profiles" / "creator"
    spool = home / "pending_messages" / "session-1.json"
    _stamp(spool, 0)

    report = migrate_profile_home(home)

    canonical = home / "pending-messages" / "session-1.json"
    assert canonical.is_file(), f"spool stranded at the root; report={report.as_dict()}"
    assert (home / "pending_messages").exists() is False, "the root spelling must be drained"
    assert not report.conflicts, report.conflicts

    assert not migrate_profile_home(home).moved


def test_the_bundled_skills_opt_out_marker_is_reachable_by_the_pass(tmp_path):
    """The opt-out marker stranded at the profile root is moved into ``skills/``."""
    home = tmp_path / "profiles" / "creator"
    marker = _stamp(home / ".no-bundled-skills", 0)
    marker.write_text("opted out\n", encoding="utf-8")

    report = migrate_profile_home(home)

    canonical = home / "skills" / ".no-bundled-skills"
    assert canonical.is_file(), f"opt-out stranded at the root; report={report.as_dict()}"
    assert canonical.read_text(encoding="utf-8") == "opted out\n", "the payload has to survive"
    assert not (home / ".no-bundled-skills").exists(), "the root spelling must be drained"
    assert not report.conflicts, report.conflicts

    assert not migrate_profile_home(home).moved


def test_every_home_root_relocation_is_reachable_by_the_pass_or_declared_exempt():
    """Every home-root relocation row names a category the pass walks, or a declared
    exemption."""
    from hermes_home_layout import PROFILE, root_entries
    from hermes_cli.layout_migration import (
        PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS,
        RELOCATED_PROFILE_CATEGORIES,
    )

    rows = {
        name: dest
        for name, dest in root_entries(PROFILE).items()
        if dest != name  # an identity row is not a relocation, so it is not this pass's problem
    }
    walked = set(RELOCATED_PROFILE_CATEGORIES) | set(PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS)
    unreachable: dict[str, list[str]] = {}
    for name, dest in sorted(rows.items()):
        category = PurePosixPath(dest).parts[0]
        if category not in walked:
            unreachable.setdefault(category, []).append(f"{name} -> {dest}")

    assert not unreachable, (
        "placement rows no pass can move; their category is in neither "
        "RELOCATED_PROFILE_CATEGORIES nor PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS: "
        f"{unreachable}"
    )
    assert not set(RELOCATED_PROFILE_CATEGORIES) & set(PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS), (
        "the exemption says this pass does not walk the category; listing it as walked too is two "
        "homes for one fact"
    )


def test_every_data_root_placement_row_is_reachable_by_the_data_pass():
    """Every DATA-root placement row names a walked category, and ``category_relocations``
    emits it."""
    from hermes_home_layout import DATA, category_names, root_entries
    from hermes_cli.layout_migration import (
        RELOCATED_DATA_ROOT_CATEGORIES,
        category_relocations,
    )

    walked = set(RELOCATED_DATA_ROOT_CATEGORIES)
    declared = set(category_names(DATA))
    placements = {name: dest for name, dest in root_entries(DATA).items() if dest != name}

    unwalked = {
        name: dest
        for name, dest in placements.items()
        if root_entries(DATA)[name].split("/", 1)[0] not in walked
    }
    assert not unwalked, (
        "data-side placement rows whose category no pass walks; the category is in neither "
        f"RELOCATED_DATA_ROOT_CATEGORIES nor any exemption: {unwalked}"
    )

    emitted = {
        entry.relpath
        for category in sorted(walked & declared)
        for entry in category_relocations(DATA, category)
    }
    stranded = {name: dest for name, dest in placements.items() if name not in emitted}
    assert not stranded, (
        "data-side placement rows no pass emits: the category is walked but "
        "category_relocations drops the row, so the validator reports the file misplaced on every "
        "run and nothing ever moves it. A row naming a machine-payload name is the case -- "
        "INSTALL_ROOT_OWNED_ENTRIES skips it because the install root already owns it, which makes "
        "the data-side row a second declared home for one name: "
        f"{stranded}"
    )


def test_every_relocatable_derived_row_names_a_category_a_pass_walks():
    """Every relocatable ``DerivedEntry`` names a category a pass walks."""
    from hermes_home_layout import DATA, INSTALL, PROFILE, derived_entries
    from hermes_cli.layout_migration import (
        PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS,
        RELOCATED_DATA_ROOT_CATEGORIES,
        RELOCATED_PROFILE_CATEGORIES,
    )

    walked_by_side = {
        PROFILE: set(RELOCATED_PROFILE_CATEGORIES) | set(PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS),
        DATA: set(RELOCATED_DATA_ROOT_CATEGORIES),
        INSTALL: set(),
    }

    unreachable: dict[str, list[str]] = {}
    for side, walked in walked_by_side.items():
        for entry in derived_entries(side):
            if entry.category is None:
                continue  # ADJACENT: travels with its base, and no category pass can reach it
            if entry.category not in walked:
                unreachable.setdefault(f"{side}:{entry.category}", []).append(
                    f"{entry.base}{entry.prefix}*{entry.suffix}"
                )

    assert not unreachable, (
        "relocatable derived rows no pass can reach: their category is in no walked tuple for "
        f"their side: {unreachable}"
    )


def test_every_slash_free_legacy_alias_head_is_reachable_by_some_pass():
    """Every slash-free ``LEGACY_ALIASES`` head is reachable through ``_legacy_dirs`` on a pass."""
    from hermes_home_layout import DATA, LEGACY_ALIASES, PROFILE
    from hermes_cli.layout_migration import (
        RELOCATED_DATA_ROOT_CATEGORIES,
        RELOCATED_PROFILE_CATEGORIES,
        _legacy_dirs,
    )

    walked_by_side = {
        PROFILE: tuple(RELOCATED_PROFILE_CATEGORIES),
        DATA: tuple(RELOCATED_DATA_ROOT_CATEGORIES),
    }
    reachable = {
        alias
        for side, categories in walked_by_side.items()
        for category in categories
        for alias, _canonical in _legacy_dirs(side, category)
    }
    home_root_heads = sorted(alias for alias, _canonical in LEGACY_ALIASES if "/" not in alias)

    assert home_root_heads, "the alias table is empty; this arm would pass on nothing"
    unreachable = [alias for alias in home_root_heads if alias not in reachable]
    assert not unreachable, (
        "legacy aliases no pass walks: a populated directory under one of these is served by "
        "get_hermes_dir while the pass reports the home converged: "
        f"{unreachable}"
    )


def test_a_populated_legacy_alias_converges_while_an_empty_stub_is_retired(tmp_path):
    """A populated legacy alias moves into its canonical path; an empty stub is retired."""
    home = tmp_path / "profiles" / "creator"
    shot = home / "browser_screenshots" / "browser_screenshot_6462049a.png"
    _stamp(shot, 0)
    (home / "audio_cache").mkdir(parents=True)
    (home / "pairing").mkdir(parents=True)

    migrate_profile_home(home)

    assert (home / "cache" / "screenshots" / shot.name).is_file(), "a populated alias must move"
    assert not (home / "browser_screenshots").exists()
    assert not (home / "audio_cache").exists(), "an empty stub in a relocated category is retired"
    assert not (home / "cache" / "audio").exists(), "retiring a stub must not create its canonical"
    assert not (home / "pairing").exists(), (
        "an empty stub is retired in every WALKED category, and platforms is walked now"
    )
    assert not (home / "platforms" / "pairing").exists(), (
        "retiring the stub must not create its canonical either"
    )

# ---------------------------------------------------------------------------
# The ``platforms`` pass
# ---------------------------------------------------------------------------


def _platforms_home(name: str) -> str:
    """The home-relative destination the contract gives the ``platforms`` row called *name*."""
    from hermes_home_layout import PROFILE, classify

    resolved = classify(PROFILE, name)
    assert resolved is not None and resolved[1] != name, f"{name!r} carries no placement row"
    assert resolved[0] == PLATFORMS, f"{name!r} is placed under {resolved[0]!r}, not {PLATFORMS!r}"
    return resolved[1]


def _profile_holding(tmp_path, stores: dict[str, str]) -> Path:
    """A profile home seeded with *stores*: home-relative path -> the bytes it holds."""
    home = tmp_path / "data" / "profiles" / "creator"
    home.mkdir(parents=True)
    for relative, contents in stores.items():
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    return home


def test_the_platforms_pass_moves_a_populated_root_store_and_drains_the_root(tmp_path):
    """A populated root store lands at the table's destination, bytes intact, and the
    root spelling is gone."""
    payload = '{"T1": {"token": "xoxb-root"}}'
    home = _profile_holding(tmp_path, {"slack_tokens.json": payload})
    root_store = home / "slack_tokens.json"
    destination = home / _platforms_home("slack_tokens.json")

    report = migrate_profile_home(home)

    assert not report.conflicts, report.conflicts
    assert destination.is_file(), f"slack_tokens.json did not reach {destination}"
    assert destination.read_text(encoding="utf-8") == payload, "the store was rewritten in transit"
    assert not root_store.exists(), "the store was copied, not moved"
    assert str(root_store) in report.moved, sorted(report.moved)


def test_the_platforms_pass_moves_a_root_directory_store_and_is_idempotent(tmp_path):
    """A directory row moves as a tree, and the second run is a no-op."""
    payload = '{"refresh_token": "root"}'
    home = _profile_holding(tmp_path, {"google_chat_user_tokens/ada@example.com.json": payload})
    root_store = home / "google_chat_user_tokens"
    destination = home / _platforms_home("google_chat_user_tokens")

    first = migrate_profile_home(home)

    assert not first.conflicts, first.conflicts
    moved = destination / "ada@example.com.json"
    assert moved.is_file(), f"the token did not reach {destination}"
    assert moved.read_text(encoding="utf-8") == payload
    assert not root_store.exists(), "the directory was copied, not moved"

    second = migrate_profile_home(home)
    assert not second.changed
    assert not second.moved and not second.merged and not second.identical


def test_a_platforms_reader_is_served_the_root_copy_until_the_pass_has_moved_it(tmp_path):
    """``get_hermes_home_path`` serves the root copy until the pass drains it, then the destination."""
    payload = '{"T1": {"token": "xoxb-root"}}'
    home = _profile_holding(tmp_path, {"slack_tokens.json": payload})
    root_store = home / "slack_tokens.json"
    destination = home / _platforms_home("slack_tokens.json")

    assert get_hermes_home_path("slack_tokens.json", category=PLATFORMS, home=home) == root_store, (
        "an un-migrated home is no longer served the root copy it holds"
    )

    migrate_profile_home(home)

    resolved = get_hermes_home_path("slack_tokens.json", category=PLATFORMS, home=home)
    assert resolved == destination, (
        "the reader kept the root spelling after the pass drained it: the fallback has no exit"
    )
    assert resolved.is_file()
    assert resolved.read_text(encoding="utf-8") == payload


def test_a_populated_root_store_is_kept_and_its_destination_is_untouched(tmp_path):
    """A directory row collision keeps both sides and blocks: the agent may not choose a side."""
    home = _profile_holding(
        tmp_path,
        {
            "google_chat_user_tokens/ada@example.com.json": '{"owner": "root"}',
            "google_chat_user_tokens/grace@example.com.json": '{"owner": "root"}',
        },
    )
    destination = home / _platforms_home("google_chat_user_tokens")
    destination.mkdir(parents=True)
    held = destination / "ada@example.com.json"
    held.write_text('{"owner": "destination"}', encoding="utf-8")
    root_store = home / "google_chat_user_tokens"

    report = migrate_profile_home(home)

    assert held.read_text(encoding="utf-8") == '{"owner": "destination"}', (
        "the destination's own copy was displaced by the source's"
    )
    kept = root_store / "grace@example.com.json"
    assert kept.is_file() and kept.read_text(encoding="utf-8") == '{"owner": "root"}', (
        "the unit merge discarded a file the destination did not have"
    )
    assert root_store.is_dir(), "a refused source tree is left where it was"
    assert report.blocked, report.conflicts
