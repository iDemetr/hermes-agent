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


def test_every_registered_payload_entry_is_machine_scoped():
    """Guard the registry itself: a user-content path added here would be
    relocated out of the user's home by the next update."""
    for entry in MACHINE_PAYLOAD:
        assert not entry.relpath.startswith("profiles/"), entry.relpath
        assert entry.relpath not in {"shared", "kanban.db"}, entry.relpath
