"""The machine payload converges onto the install side exactly once.

Regression cover for the APP_DATA/USER_DATA split: a machine that declares
HERMES_INSTALL_DIR had its launchers, tool store and install identity written
into its user data, because the machine root followed HERMES_HOME. This module
moves them; the tests pin the merge rule (newer file wins, equal time is never
guessed), that a second run is a no-op, and that user data is left alone.

The home-root relocation passes are covered here too, for what they SAY rather
than for what they move: an ADJACENT name that never moves is refused once per
run, and a name travelling with its base is not refused at all.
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
    """APP_DATA holding the code, USER_DATA holding the profile and the payload
    a pre-split layout left behind."""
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


def test_a_refused_adjacent_name_is_reported_once_per_run_not_once_per_category(tmp_path):
    """A sidecar is declared beside its BASE, not inside a category, so every category pass
    over one home reaches it and refuses it again.

    Three categories, three identical sentences about the same ``state.db-wal``: the
    repetition is the arithmetic of the loop nesting and not of anything on disk, and a report
    that says the same thing three times is one nobody reads. The refusal itself is unchanged --
    these are genuinely not relocated on their own -- so what is pinned is that a name survives
    a run once, in a stable order, and that a second run over the same home says the same thing.

    The base here belongs to a category this run does NOT walk (``state``), and that is what keeps
    the refusal true: a pass over ``cache``/``runtime`` must not touch a ``state/`` entry. The run
    that DOES own the base moves the sidecars with it and reports no refusal -- that half is
    ``test_a_sidecar_whose_base_moves_is_not_reported_as_kept``.
    """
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
    """The refusal and the move cannot both be true in one run.

    ``state.db`` relocates into ``state/`` and its ``-wal``/``-shm`` travel with it as one unit.
    The ``cache`` pass reaches the sidecars first and refuses them; the ``state`` pass then moves
    them with the base. The whole-run report has to drop that sentence once the run is assembled,
    or it tells an operator the same path was kept and moved.
    """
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
    """The correctness rule the dedup must not cost: a name that moves WITH its base is not refused.

    ``kanban.db`` relocates into ``kanban/`` and its locks are ADJACENT to it, so the unit moves
    together and the locks end up beside the database they guard. Naming one in ``kept`` would
    say the opposite -- that it stayed put -- which is the lie the ``derived[1] in relocating``
    check exists to prevent, so this is the half of the rule that is correctness rather than
    cosmetics. ``auth.lock`` on the same root is the contrast: its base is the PINNED
    ``auth.json``, nothing moves, and it is refused exactly once however many categories are asked.
    """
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
    """``state-snapshots/`` is USER CONTENT, and a unit merge may not delete it.

    The rule this test pins CHANGED on 2026-10-20, and the change is the point of it.
    The old rule merged a populated ``state-snapshots/`` into ``backups/`` as a unit:
    the destination's copy of a same-named snapshot won, the source's copy was dropped,
    and the source tree was deleted. On a real home that deleted a pre-update snapshot
    tree because ``backups/`` already existed -- the incident the Layout Migration
    Policy v1 was written for.

    Policy v1 says a non-empty user directory collision KEEPS BOTH SIDES AND BLOCKS.
    Only a human can say which copy of a snapshot is the right one, and the agent may
    not choose a side silently. So what is pinned here is the refusal:

    * the source tree is INTACT afterwards -- every snapshot, byte for byte;
    * the destination is untouched, including the snapshot it already had;
    * the report names the collision and says why;
    * a second run says the same thing and moves nothing, because a refusal is not a
      job that has been done.
    """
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
    # A pre-update archive already in the destination must survive untouched, and a
    # snapshot already merged by an earlier run must keep the destination's copy.
    _stamp(kept / "pre-update-2026-08-14-063400.zip", 0)
    merged = kept / "20260901-040000"
    merged.mkdir(parents=True)
    (merged / "state.db").write_bytes(b"destination copy")

    report = migrate_profile_home(home, categories=("backups",))

    # The source is untouched: no snapshot lost, no snapshot emptied.
    assert (source / "20260814-203829" / "state.db").read_bytes() == b"20260814-203829"
    assert (source / "20260901-040000" / "manifest.json").is_file()
    # The destination is untouched too: the refusal is not a half-merge.
    assert (kept / "pre-update-2026-08-14-063400.zip").is_file()
    assert (merged / "state.db").read_bytes() == b"destination copy"
    assert not (kept / "20260814-203829").exists(), "nothing was carried over either"
    assert report.blocked, report.conflicts
    assert any(str(source) in line for line in report.conflicts), report.conflicts

    second = migrate_profile_home(home, categories=("backups",))
    assert second.changed is False, second.as_dict()
    assert second.conflicts == report.conflicts, "an unchanged home reports the same refusal"
    assert (source / "20260814-203829" / "state.db").is_file(), "a refused source is never re-touched"

    # And the root spelling is what the validator calls out, which is the whole point of
    # keeping it a relocation rather than declaring it: a home that has not run this yet
    # reports honestly instead of looking conformant.
    unmigrated = tmp_path / "not-migrated"
    _stamp(unmigrated / "state-snapshots" / "x" / "state.db", 0)
    report_2 = check_home(PROFILE, unmigrated)
    assert [(m.name, m.reason, m.belongs) for m in report_2.misplaced] == [
        ("state-snapshots", "relocated", "backups")
    ], report_2.misplaced



def test_the_checkpoint_store_converges_into_backups_and_is_idempotent(tmp_path):
    """``checkpoints/`` is no longer a category; the shadow store has to actually move.

    The sibling of the ``state-snapshots`` case above, and pinned the same four ways, because the
    two moves differ in exactly the way that decides whether a table row is reachable:

    * a POPULATED store lands under ``backups/checkpoints/``, and the store keeps its internal
      shape -- ``store/`` is one git object database, so it has to arrive as a whole, not as a
      scatter of loose files;
    * the root spelling is GONE, because "drained" is this series' convergence marker: a leftover
      root ``checkpoints/`` is what the validator calls ``misplaced`` for ever after;
    * it is IDEMPOTENT, so a second run finds a drained source and says nothing;
    * an EMPTY root ``checkpoints/`` does not SHADOW the migrated store. That is the half that
      is easy to leave out: the stub is what an install or a hand-made directory leaves behind,
      and if the reader resolved to it the store under ``backups/`` would be invisible while the
      home still reported clean.
    """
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

    # The empty stub, beside a store that is already where the contract says it is.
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

    # And the root spelling is still what the validator calls out on a home that has not run
    # this yet, which is the reason the row keeps a different destination spelling.
    unmigrated = tmp_path / "not-migrated"
    _stamp(unmigrated / "checkpoints" / "store" / "HEAD", 0)
    misplaced = check_home(PROFILE, unmigrated).misplaced
    assert [(m.name, m.reason, m.belongs, m.grouping) for m in misplaced] == [
        ("checkpoints", "relocated", "backups/checkpoints", "backups/checkpoints")
    ], misplaced


def test_a_subcategory_whose_source_equals_its_target_does_not_delete_the_tree(tmp_path):
    """The destruction guard for ``backups/checkpoints``, and the reason the list builder skips it.

    ``subcategory_relocations`` builds each source as ``<parent>/<name>`` because that pass exists
    to gather an entry LOOSE in its parent category. ``backups/checkpoints`` declares a home-root
    entry it places at the grouping's own path, so the source it computed and the target the
    contract gave are the same directory -- and there is nothing loose to gather, because the
    whole store arrived at the home root as one unit and moves through ``category_relocations``.

    Handed to ``merge_tree`` anyway, one path arrives as both arguments, ``target`` is each
    ``child`` of itself, the unit merge takes the "destination's copy wins" branch for every
    entry, and ``src.rmdir()`` deletes what is left. That happens on EVERY CLI startup, on a
    converged home, with no error anywhere -- so the assertion is survival of a store that has
    nothing to be migrated, which is the only state in which the pass should be a no-op.
    """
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

    # Every category, not just ``backups``: the subcategory pass runs on all of them.
    for category in ("cache", "state", "runtime", "logs", "backups", "pending-messages"):
        migrate_category_root(home, category=category)

    assert (store / "store" / "HEAD").is_file(), "the migration deleted a converged store"
    assert (store / "store" / "objects" / "aa" / "bb").is_file()
    assert (store / ".last_prune").is_file()
    assert store.is_dir(), "the checkpoint base itself was removed"

    # The builder is where the answer lives: an entry it does not emit cannot be handed to the
    # merge, so the invariant is pinned on the LIST and not only on the effect.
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
    # A tombstoned profile: still a directory, still reported, still no-opped.
    tombstoned = data_root / "profiles" / ".deleted"
    tombstoned.mkdir()
    (tombstoned / "retired").write_text("deleted\n", encoding="utf-8")
    # Not a directory, and not a profile: a stray file at the profiles root.
    (data_root / "profiles" / "README.txt").write_text("not a profile\n", encoding="utf-8")
    return data_root


def test_all_profile_homes_returns_real_directories_in_name_order(tmp_path):
    """Membership is "which directories exist", not "which profiles are healthy".

    The served-set enumerator would drop the tombstoned home and any marker-less
    directory, and this must not: a coverage report whose membership shrinks with the
    thing it reports can print "all converged" over nothing at all.
    """
    data_root = _profiles_root(tmp_path)

    found = all_profile_homes(data_root)

    assert found == [data_root / "profiles" / name for name in ("creator", "default", "job-hunter")], found
    # Name order, not listing order: the table is diffed between runs.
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
        # Converged means DRAINED, and drained is the only convergence marker this pass has.
        assert not (home / "state-snapshots").exists(), home
        assert (home / "backups" / "20260901-040000" / "state.db").is_file(), home
        assert (home / "state" / "state.db").is_file(), home
        assert (home / "state" / ".env").is_file(), home
        # And the validator agrees with the pass's own claim, independently.
        check = check_home(layout.PROFILE, home)
        assert not check.misplaced, (home, check.misplaced)
        assert not check.undeclared, (home, check.undeclared)


def test_a_second_fleet_call_is_a_no_op_for_every_profile(tmp_path):
    """Idempotence across the WHOLE set, not for one home.

    Per-home idempotence is already covered above; what this adds is that running the
    fleet twice converges nothing the second time, so "run it until it is quiet" is a
    safe instruction to give someone holding five real profiles.
    """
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
    """One profile arrives holding a relocation; its siblings hold none. Both must be told apart.

    ``MigrationReport.changed`` is the whole distinction, and a summary that printed only a
    total would say the same thing about "converged five homes" and "moved one file, then
    found four already done" — the first claim is what an operator needs to make.
    """
    data_root = _profiles_root(tmp_path)
    busy, quiet = all_profile_homes(data_root)[0], all_profile_homes(data_root)[1]
    _stamp(busy / "state-snapshots" / "20260901-040000" / "state.db", 0)

    results = dict((home, report) for home, report in migrate_all_profiles(data_root))

    assert results[busy].changed and results[busy].moved, "the busy profile reports what it moved"
    assert not results[quiet].changed, "a home with nothing to move reports nothing"
    assert results[quiet].conflicts == [], "no conflict is not a failure"

    # The settled fleet, run again: nobody moved anything this time.
    assert all(not report.changed for _, report in migrate_all_profiles(data_root))


def test_a_conflict_in_one_profile_does_not_stop_the_others_and_is_still_reported(tmp_path):
    """An unresolvable collision is a per-profile fact, not a fleet-wide abort.

    The collision is manufactured the way the machine produces one: the same file in
    both places with EQUAL mtimes and DIFFERENT bytes, which the merge refuses rather than
    guess at. If the loop stopped there, the profiles after it would silently never be
    migrated and the run would print a clean summary over three of five homes.
    """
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
    # The homes BEFORE and AFTER the conflicting one both converged.
    for home in (homes[1], after):
        assert by_home[home].moved, (home, by_home[home].as_dict())
        assert (home / "backups" / "20260901-040000" / "state.db").is_file(), home
    assert [home for home, _ in results] == homes, "every home is still reported, conflict or not"


def test_the_fleet_entry_point_exits_non_zero_on_any_conflict_and_stays_profile_only(
    tmp_path, monkeypatch, capsys
):
    """The flag converges PROFILES, and the machine/data passes stay out of it.

    Both halves matter on a live machine. The machine and data roots are already
    converged by the time anyone runs this, so repeating them would report work nobody
    asked for as work someone needed; and a conflict is exactly the case where the exit
    status is the only signal a script can read, so it has to be non-zero.
    """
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
    """No flag, unchanged behaviour: the machine root, the data root, the ACTIVE profile.

    The regression this guards is the tempting one — wiring the fleet pass into the CLI
    start, which would walk five real profiles on every launch. ``argv=None`` has to keep
    reading the ACTIVE profile only, and this pins it.
    """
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
    # argv=None reads sys.argv, so pin it to "no flags" -- this exercises the genuine
    # zero-argument call, which is how `python -m hermes_cli.layout_migration` arrives here.
    monkeypatch.setattr("sys.argv", ["python -m hermes_cli.layout_migration"])

    layout_migration.main()

    assert seen == [None], "home=None means get_hermes_home(): the active profile, exactly as before"
    assert (every[0] / "state-snapshots").is_dir(), "no flag means no other profile is walked"


def test_the_shared_category_junctions_are_never_relocation_targets(tmp_path):
    """``lsp`` and ``pets`` are junctions to ``<data root>/shared`` in a real profile home.

    The declared-convention pair is what makes them safe: the validator judges a link by
    NAME (:func:`hermes_home_layout_check._is_directory`) so it never descends one, and the
    removal guard never recurses into one. What is pinned here is the third half — that
    neither name is a relocation SOURCE at all, so the mover has nothing to walk into. If
    either became a placement row, this test would name the tree whose deletion is at risk
    instead of leaving it to be discovered on a real machine.
    """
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
    """A spool file stranded at the root has to be able to reach its category.

    The contract declared BOTH sides of this already -- ``Category("pending-messages")`` and the
    rename row ``pending_messages -> pending-messages`` -- and the writer was repointed to the
    category path long ago (``gateway.shutdown_flush._canonical_flush_dir`` resolves the row).
    What was missing was ``pending-messages`` in ``RELOCATED_PROFILE_CATEGORIES``, which is the
    list the pass iterates, so the row was correct and unreachable at the same time: the
    validator reported ``misplaced`` on every re-run and nothing ever moved.

    So the assertion is the MOVE, not the row. A category absent from that list and a category
    whose every reader is already repointed produce an identical report, which is exactly why the
    stale root spelling survived a pass that claimed to converge the home.
    """
    home = tmp_path / "profiles" / "creator"
    spool = home / "pending_messages" / "session-1.json"
    _stamp(spool, 0)

    report = migrate_profile_home(home)

    canonical = home / "pending-messages" / "session-1.json"
    assert canonical.is_file(), f"spool stranded at the root; report={report.as_dict()}"
    assert (home / "pending_messages").exists() is False, "the root spelling must be drained"
    assert not report.conflicts, report.conflicts

    # Idempotent: the second run has nothing left to move, and re-running must not
    # re-create an empty category beside a home that has already converged.
    assert not migrate_profile_home(home).moved


def test_the_bundled_skills_opt_out_marker_is_reachable_by_the_pass(tmp_path):
    """``skills`` is the same defect ``pending-messages`` was, on the row the opt-out lives on.

    ``PROFILE_ROOT_ENTRIES`` declares ``.no-bundled-skills -> skills/.no-bundled-skills`` and
    every reader resolves that row rather than joining a literal (``tools.skills_sync``,
    ``hermes_cli.profiles.no_bundled_skills_marker_path``), so nothing writes the root spelling
    any more. What ``skills`` was missing from ``RELOCATED_PROFILE_CATEGORIES`` -- the tuple the
    pass iterates -- meant the marker never left the root: the populated-ROOT fallback in
    ``get_hermes_home_path`` kept serving the opt-out, so the home looked healthy while the
    validator reported ``misplaced`` on every run and nothing ever moved. A row in the contract
    says where a name BELONGS; only this list says the pass can GET it there.

    So the assertion is the MOVE, for the same reason as ``pending-messages``: an absent category
    and a category whose readers are already repointed produce an identical report.
    """
    home = tmp_path / "profiles" / "creator"
    marker = _stamp(home / ".no-bundled-skills", 0)
    marker.write_text("opted out\n", encoding="utf-8")

    report = migrate_profile_home(home)

    canonical = home / "skills" / ".no-bundled-skills"
    assert canonical.is_file(), f"opt-out stranded at the root; report={report.as_dict()}"
    assert canonical.read_text(encoding="utf-8") == "opted out\n", "the payload has to survive"
    assert not (home / ".no-bundled-skills").exists(), "the root spelling must be drained"
    assert not report.conflicts, report.conflicts

    # Idempotent: a second run has nothing left to move.
    assert not migrate_profile_home(home).moved


def test_every_home_root_relocation_is_reachable_by_the_pass_or_declared_exempt():
    """The rule the two placement tables between them do not state on their own.

    A home-root row whose destination differs from its name can only ever be moved if the pass
    walks the category that destination names, because that tuple -- not the contract -- is what
    the pass iterates. So the contract row and the mover can disagree silently and the disagreement
    is invisible from either side: ``check_home_layout`` compares DISK against the table, so a
    missing category reads as ``misplaced`` forever and nothing else. That is the blocker twice
    (``pending-messages``, then ``skills``), and both times every individual assertion stayed
    green.

    So the assertion is the CROSS-REFERENCE, derived from both tables: take every relocation row
    from the contract, take every category the pass walks, and require the first path segment of
    each row to be covered. A category in neither is a gap this fails. A category in
    ``PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS`` is not a gap but a DEFERRAL nobody ever signed
    off on -- ``platforms`` was relocated by the DATA-root pass, the eleven profile-side rows came
    with it, and their readers were never repointed, so the profile-side pass does not walk the
    category and a root copy stays reported ``misplaced`` until they are. Declaring it is still
    what lets this be a rule rather than an observation of the table as it stands today: naming the
    deferral is what stops the invariant failing on a gap someone is already tracking, without
    anyone mistaking the tracking for the work.

    Both sides are read from the tables: no name is written down here, so a category added to
    either one is covered the moment it exists rather than needing this test edited with it.
    """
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
    """The same cross-reference on the DATA side, where the twin defect is already a row.

    Two roots, two placement tables, and until now one invariant covering only the profile's. The
    DATA-root pass walks a tuple of its own (:data:`RELOCATED_DATA_ROOT_CATEGORIES`), so the same
    two ways a row can be stranded are open here -- and only the first of them is a missing
    category:

    * its category is in neither the walked tuple nor an exemption, so no pass ever reaches it;
    * its category IS walked, but :func:`category_relocations` does not EMIT the row. The DATA
      side skips every name in :data:`INSTALL_ROOT_OWNED_ENTRIES`, on the sound ground that one
      name must not have two homes. The skip is right; the row that trips it is not -- a name the
      machine pass already carries onto the install root does not need a second home declared
      under the data root, and the install side declares this one in place.

    So the assertion is against the function's OUTPUT rather than against the walked tuple, because
    "the category is walked" is the weaker half and would pass on both defects: the category can be
    walked while the row is dropped on the way. Both sides are read from the tables and the code;
    no name is written here.

    The assertion earned its second arm on the day it was written: ``install_id``, the one name
    both placement tables answered for, whose data-side row the install-root-owned skip dropped --
    and on a single-tree install, where the machine pass declines because its two roots are one
    path, dropped it with no pass left to move the file. That row is gone: the install root owns
    the name in place, so the data side declares no home for it at all. What remains is the part
    worth keeping -- a rule over every row rather than a row, which is why it is this test and not
    a reproduction of ``install_id`` that would have to be deleted with it.
    """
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
    """The third shape of declared home, which the first two reachability arms cannot see.

    ``category_relocations`` reads the placement table, ``derived_relocations`` reads
    ``_DERIVED_ENTRIES`` through :func:`layout.classify_derived`, and those are different tables.
    A ``DerivedEntry`` whose category is not in a walked tuple is therefore invisible to an
    invariant built on the placement table alone: the pattern still matches, the pass still never
    asks for that category, and a lock stays at a profile root with its validator reporting
    ``misplaced`` on every run. Nothing today is wrong here -- every relocatable row names a
    walked category -- and the point is that the NEXT one is caught by a rule rather than by a
    person reading the table.

    ADJACENT rows are excluded structurally, for the reason :func:`derived_relocations` gives:
    ``category is None`` means the name belongs beside its base and moves with it, and no walked
    category could ever reach it. Flagging them would be flagging the rule, not a gap. The
    install side is included with an empty walked set because it declares no relocation pass at
    all, so a relocatable row there is unreachable by construction.
    """
    from hermes_home_layout import DATA, INSTALL, PROFILE, derived_entries
    from hermes_cli.layout_migration import (
        PROFILE_CATEGORIES_WITHOUT_A_HOME_ROOT_PASS,
        RELOCATED_DATA_ROOT_CATEGORIES,
        RELOCATED_PROFILE_CATEGORIES,
    )

    walked_by_side = {
        # The exemption counts as reachable here: this arm asks whether SOME pass walks the
        # category, and the profile placement rows are judged by the same pair of tuples above.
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
    """``LEGACY_ALIASES`` is a fourth declared home, and it is read by neither reachability arm.

    ``migrate_category_root`` ends with :func:`_legacy_dirs`, which is the only consumer of the
    alias table, and it filters on the alias's canonical category rather than on the placement
    table. So an alias into a category no pass walks is exactly as stranded as a placement row
    would be -- a populated directory the reader is still being served by ``get_hermes_dir`` while
    the pass reports it as converged -- and nothing compares the two.

    Reachability is therefore asked through :func:`_legacy_dirs` itself rather than by re-deriving
    its filter, because the filter is the thing that would have to change for a gap to open and a
    hand-copied version of it in the test would agree with a stale table forever. And it is asked
    over BOTH sides: the filter ignores the side argument, so the categories of two passes are
    candidates for one alias table.

    The exemption tuple is deliberately NOT in the walked set here, unlike the placement-row arm,
    and that disagreement is what this test pins rather than smooths over. The two arms ask
    different questions on purpose: the placement-row arm accepts a category as reachable when it
    is walked OR when a deferral names it, so a deliberate gap stays visible in exactly one place;
    this arm accepts only what a pass actually runs, because an alias judged by the exemption would
    read as reachable on the strength of a decision to do nothing. With the tuple empty the two
    coincide today -- ``platforms`` is walked, so ``pairing`` -> ``platforms/pairing`` converges
    like every other alias (see ``test_a_populated_legacy_alias_converges_while_an_empty_stub_is_
    retired``) -- and they are kept apart anyway so that the NEXT deferral, declared into that
    tuple, fails here and passes there instead of being invisible in both.

    Alias heads containing a slash are excluded for the same reason ADJACENT derived rows are: a
    nested head is not a home-root name, ``_legacy_dirs`` filters them out by construction, and the
    pass that gathers them is a different one.
    """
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
    """``LEGACY_ALIASES`` was reachable for the EMPTY case only, and that is a half-answer.

    ``get_hermes_dir`` hands a reader the root spelling while it holds anything, so a POPULATED
    alias is a directory the reader is still being served from -- the one case with something to
    converge. The pass could only ``rmdir`` the empty stubs and reported the populated ones as
    ``kept`` forever, so a real screenshot sat at a profile root indefinitely while the report
    said the home had converged.

    Two questions about one table, pinned together because they are decided by the same branch:
    a POPULATED alias moves into its canonical path, and an EMPTY stub is RETIRED -- removed, with
    no canonical path created for it.

    ``pairing`` -> ``platforms/pairing`` was the third case this used to hold, and its premise is
    what changed. ``platforms`` was a declared non-goal of the profile pass, so the question "what
    does this pass do with an empty alias in a category it does not walk" had the answer "nothing",
    and the empty ``pairing/`` every real profile here carries sat there indefinitely. The category
    is walked now, and an empty stub there is a stub like any other: retired, reported ``moved``,
    with no ``platforms/pairing/`` conjured up to receive a directory that held nothing. Nothing is
    lost by retiring it -- ``get_hermes_dir``'s emptiness rule already ignored it, so no reader was
    being served from it -- and what is gained is that the home stops accumulating stubs the pass
    cannot speak for. It is asserted on the ABSENCE of both spellings, because an empty stub that
    was retired and an empty stub that was relocated are the same disk state and only one of them
    is what happened.
    """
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
# The ``platforms`` pass: the ten stores that moved out of the home root
# ---------------------------------------------------------------------------


def _platforms_home(name: str) -> str:
    """The home-relative destination the contract gives the ``platforms`` row called *name*.

    Read off the placement table rather than written out, for the reason the rest of this file
    never spells a destination: a literal here would keep passing after the row moved again, which
    is the drift these tests exist to catch. Asserting the row is a PLACED ``platforms`` entry is
    what makes the answer below a relocation at all -- a row whose destination equals its name
    would satisfy the lookup and prove nothing.
    """
    from hermes_home_layout import PROFILE, classify

    resolved = classify(PROFILE, name)
    assert resolved is not None and resolved[1] != name, f"{name!r} carries no placement row"
    assert resolved[0] == PLATFORMS, f"{name!r} is placed under {resolved[0]!r}, not {PLATFORMS!r}"
    return resolved[1]


def _profile_holding(tmp_path, stores: dict[str, str]) -> Path:
    """A profile home seeded with *stores*: home-relative path -> the bytes it holds.

    Keys are paths, not names joined to contents by a separator, because two of the rows are
    DIRECTORIES and a spelling that cannot say so would seed a loose file where the contract has a
    tree -- a pass that moved nothing would then look like a pass that moved the wrong thing. Every
    store is POPULATED for the same reason: a row this pass moves has to have something to move,
    and a store seeded empty would let a pass that only ``rmdir``\\ ed it pass for one that
    relocated it.
    """
    home = tmp_path / "data" / "profiles" / "creator"
    home.mkdir(parents=True)
    for relative, contents in stores.items():
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    return home


def test_the_platforms_pass_moves_a_populated_root_store_and_drains_the_root(tmp_path):
    """What the ``platforms`` tuple entry bought, and the only thing it could have bought.

    A placement row with no pass behind it is the ``check_home`` verdict ``misplaced`` that never
    changes, and a pass that moves it under a reader that still spells the root produces an adapter
    that silently stops finding its own tokens -- no error, an auth prompt. So this asserts the
    move itself: the store lands at the destination the table gives, its bytes intact, and the root
    spelling is GONE rather than copied, which is what stops the two spellings from drifting apart
    the way ``spawn-ledger.json`` did.
    """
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
    """The DIRECTORY rows, whose merge mode is ``unit`` because they hold no filename extension.

    ``google_chat_user_tokens/`` is per-user refresh tokens, one file per address, so the home-root
    copy is a whole directory rather than a loose file and the move has to carry a tree. The second
    run is part of the claim rather than a formality: a pass that reported the same directory on
    every CLI startup would be one nobody could turn on, and the marker it would otherwise use is a
    home-root entry this series' own validator reports as undeclared.
    """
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
    """The ladder property the whole relocation rests on, on the side that is easy to break.

    ``get_hermes_home_path`` hands back the ROOT spelling while the root copy still has content,
    because an install whose migration has not run yet must go on serving the state it has. Remove
    that fallback and every reader of these ten names stops working on the first upgrade until the
    pass completes; keep it after the pass and the root spelling never goes away, because the reader
    is what decides. So both ends are asserted on the same home, one migration apart: the root copy
    wins before, the destination wins after, and the answer in between is the one file that exists.
    """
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
    """``google_chat_user_tokens`` is a directory row, and a directory row is USER CONTENT.

    The rule CHANGED on 2026-10-20, and the change is the point of it. The old unit
    merge treated a same-named entry on both sides as one artifact already unpacked in
    both: the DESTINATION's copy won and the source's went, and the source tree was
    dropped. For a directory of per-account token files that means deciding, silently,
    which of two different files is the real one -- and policy v1 says the agent may not
    choose a side silently.

    So the pinned behaviour is the refusal: the source's UNIQUE file is still there (it
    was not carried over and it was not deleted), the destination's own copy is still
    the destination's, and the report says the collision was refused.
    """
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
