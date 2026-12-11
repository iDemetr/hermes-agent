"""Tests for hermes_cli.process_identity — spawn tags, the install-wide spawn
ledger, and the updater's ledger-identified reap rung.

Layer context (Aug 2026, after the 12-minute Windows update hang): reapers
previously inferred process lineage from PPIDs and cmdline shape. These
primitives make identity positive instead: spawners stamp children
(HERMES_SPAWN), long-lived processes self-register (pid, create_time,
purpose, spawner) in ``<data root>/state/spawn-ledger.json``, and
`hermes update` reaps holders the ledger PROVES are orphaned backends — in any
update context, no hand-off contract needed.

The ledger is a DATA-root artifact: ``_ledger_path`` joins ``state/`` onto
``get_default_hermes_root()``, and the placement is asserted directly below rather
than left to the patching tests, every one of which stubs ``_ledger_path`` and so
cannot see it. Those tests are about the pruning and filtering RULES; this one is
about where the file is, and it is the only assertion that would notice the
resolver being repointed at a different root.

Runs on any host: psutil interactions go through a fake module.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hermes_cli import process_identity as pi


class _FakeNoSuchProcess(Exception):
    pass


def _fake_psutil(procs: dict[int, float]):
    """pid -> create_time; missing pid raises NoSuchProcess."""

    def _process(pid: int):
        if pid not in procs:
            raise _FakeNoSuchProcess(pid)
        proc = MagicMock()
        proc.pid = pid
        proc.create_time.return_value = procs[pid]
        return proc

    return types.SimpleNamespace(Process=_process, NoSuchProcess=_FakeNoSuchProcess)


# ---------------------------------------------------------------------------
# Spawn tags
# ---------------------------------------------------------------------------

def test_spawn_tag_roundtrip():
    with patch.dict(sys.modules, {"psutil": _fake_psutil({999: 1234.5})}):
        with patch.object(pi.os, "getpid", return_value=999):
            raw = pi.build_spawn_tag("serve", project_root=Path("/x/install"))
    tag = pi.parse_spawn_tag(raw)
    assert tag is not None
    assert tag.purpose == "serve"
    assert tag.spawner_pid == 999
    assert tag.spawner_create == pytest.approx(1234.5, abs=0.01)
    assert tag.install == pi.install_id(Path("/x/install"))


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "v0:abc:serve:1:2.0",          # wrong version
        "v1:abc:serve:notanint:2.0",   # bad pid
        "v1:abc:serve:-4:2.0",         # non-positive pid
        "v1::serve:10:2.0",            # empty install
        "v1:abc::10:2.0",              # empty purpose
        "v1:abc:serve:10",             # wrong arity
        "v1:abc:serve:10:zzz",         # bad create
    ],
)
def test_parse_spawn_tag_rejects_malformed(raw):
    assert pi.parse_spawn_tag(raw) is None


def test_parse_spawn_tag_dash_create_is_none():
    tag = pi.parse_spawn_tag("v1:abcdef:serve:42:-")
    assert tag is not None
    assert tag.spawner_create is None


def test_desktop_style_tag_parses():
    # The Electron side emits install `-` with a winms-derived create time.
    tag = pi.parse_spawn_tag("v1:-:serve:5100:1755689000.123")
    assert tag is not None
    assert tag.spawner_pid == 5100


def test_install_id_stable_and_path_scoped():
    a = pi.install_id(Path("/opt/hermes"))
    assert a == pi.install_id(Path("/opt/hermes"))
    assert a != pi.install_id(Path("/opt/other"))
    assert len(a) == 12


def test_the_ledger_lives_under_the_data_roots_state_not_a_profile_or_the_install_root(tmp_path, monkeypatch):
    """The placement, asserted against the real resolver with three genuinely distinct roots.

    The ledger is one install-wide file at ``<data root>/state/spawn-ledger.json``: both readers of
    it (the updater's orphan-proof rung and the Electron attach ladder) resolve the DATA root, and
    neither can enumerate ``profiles/``. This assertion is worth nothing unless the three roots
    are actually different — on a single-tree install (no ``HERMES_INSTALL_DIR``) the install root
    IS the data root, and "not the install root" would pass by accident. So the split is declared
    FIRST, and every root that must NOT hold the file is checked against a real second path.
    """
    import hermes_constants as hc

    root = tmp_path / ".hermes"
    default = root / "profiles" / "default"
    default.mkdir(parents=True)
    (default / "config.yaml").write_text("telemetry: {}\n", encoding="utf-8")
    profile = root / "profiles" / "research"
    profile.mkdir()
    install = tmp_path / "install"
    install.mkdir()

    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setenv("HERMES_INSTALL_DIR", str(install))

    # A bare root whose default profile is live redirects to it, so `HERMES_HOME=<root>` names a
    # PROFILE home while `get_default_hermes_root()` is the root holding it — the three roots the
    # assertions below separate are three distinct directories, not one path spelled three ways.
    assert hc.get_hermes_home() == default
    assert hc.get_default_hermes_root() == root
    assert hc.get_install_root_dir() == install
    assert len({default, root, install}) == 3

    assert pi._ledger_path() == root / "state" / "spawn-ledger.json"

    # A profile-pinned HERMES_HOME does not move it: the roster belongs to the install, and each
    # entry names its own profile, so a per-profile copy would need a reader that enumerates them.
    monkeypatch.setenv("HERMES_HOME", str(profile))
    assert hc.get_hermes_home() == profile
    assert pi._ledger_path() == root / "state" / "spawn-ledger.json"
    assert not pi._ledger_path().is_relative_to(profile)
    assert not pi._ledger_path().is_relative_to(install)


def test_a_populated_data_root_copy_is_not_served_over_the_canonical_state_path(tmp_path, monkeypatch):
    """The refusal to adopt a legacy ladder, which is the one behaviour the join has over
    ``get_data_root_path``.

    ``get_data_root_path`` returns the root spelling while a root copy still holds content. A
    reader that adopted that would keep writing a second file indefinitely and the two would drift,
    which is the failure the whole one-spelling argument exists to prevent. The contract row still
    MOVES the stray copy (``category_relocations``/``migrate_data_root`` handle it) and the
    validator still reports it ``misplaced``; what the writer does is mint one canonical file and
    leave the stray to the migration rather than serving it forever.
    """
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / ".hermes"))
    (tmp_path / ".hermes").mkdir()
    assert pi._ledger_path() == tmp_path / ".hermes" / "state" / "spawn-ledger.json"

    legacy = tmp_path / ".hermes" / "spawn-ledger.json"
    legacy.write_text("[]", encoding="utf-8")
    assert pi._ledger_path() == tmp_path / ".hermes" / "state" / "spawn-ledger.json"


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------

def _entry(pid, create, purpose="serve", install=None, spawner_pid=None, spawner_create=None):
    return {
        "pid": pid,
        "create_time": create,
        "purpose": purpose,
        "install": install or pi.install_id(Path("/x/install")),
        "spawner_pid": spawner_pid,
        "spawner_create": spawner_create,
        "registered_at": 0.0,
        "argv": "",
    }


def test_register_self_writes_and_prunes_dead(tmp_path):
    ledger = tmp_path / "spawn-ledger.json"
    # Pre-existing: pid 300 dead, pid 400 alive.
    ledger.write_text(json.dumps([_entry(300, 1.0), _entry(400, 2.0)]), encoding="utf-8")
    fake = _fake_psutil({400: 2.0, 999: 50.0})
    with patch.dict(sys.modules, {"psutil": fake}), \
         patch.object(pi, "_ledger_path", return_value=ledger), \
         patch.object(pi.os, "getpid", return_value=999):
        assert pi.register_self("serve", project_root=Path("/x/install")) is True
    entries = json.loads(ledger.read_text(encoding="utf-8"))
    pids = {e["pid"] for e in entries}
    assert pids == {400, 999}  # 300 pruned as provably dead
    me = next(e for e in entries if e["pid"] == 999)
    assert me["purpose"] == "serve"
    assert me["create_time"] == pytest.approx(50.0, abs=0.01)


def test_register_self_survives_non_utf8_argv(tmp_path):
    ledger = tmp_path / "spawn-ledger.json"
    fake = _fake_psutil({999: 50.0})
    bad_argv = ["hermes", "serve", os.fsdecode(b"/tmp/project-\xff")]  # surrogate-escaped path
    with patch.dict(sys.modules, {"psutil": fake}), \
         patch.object(pi, "_ledger_path", return_value=ledger), \
         patch.object(pi.os, "getpid", return_value=999), \
         patch.object(sys, "argv", bad_argv):
        assert pi.register_self("serve", project_root=Path("/x/install")) is True
    me = next(e for e in json.loads(ledger.read_text(encoding="utf-8")) if e["pid"] == 999)
    assert me["argv"] == " ".join(bad_argv)


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits are platform-specific")
def test_register_self_writes_ledger_with_0600(tmp_path):
    ledger = tmp_path / "spawn-ledger.json"
    fake = _fake_psutil({999: 50.0})
    old_umask = os.umask(0o022)  # permissive umask: the mode must come from the writer, not the env
    try:
        with patch.dict(sys.modules, {"psutil": fake}), \
             patch.object(pi, "_ledger_path", return_value=ledger), \
             patch.object(pi.os, "getpid", return_value=999):
            assert pi.register_self("serve", project_root=Path("/x/install")) is True
    finally:
        os.umask(old_umask)

    assert stat.S_IMODE(os.stat(ledger).st_mode) == 0o600


def test_register_self_inherits_spawn_tag_lineage(tmp_path):
    ledger = tmp_path / "spawn-ledger.json"
    fake = _fake_psutil({999: 50.0})
    env = {pi.SPAWN_ENV_VAR: "v1:-:serve:777:123.000"}
    with patch.dict(sys.modules, {"psutil": fake}), \
         patch.dict(pi.os.environ, env, clear=False), \
         patch.object(pi, "_ledger_path", return_value=ledger), \
         patch.object(pi.os, "getpid", return_value=999):
        pi.register_self("serve", project_root=Path("/x/install"))
    me = json.loads(ledger.read_text(encoding="utf-8"))[0]
    assert me["spawner_pid"] == 777
    assert me["spawner_create"] == pytest.approx(123.0, abs=0.01)


def test_register_self_falls_back_to_desktop_parent_env(tmp_path):
    # Legacy Desktop: no HERMES_SPAWN, but HERMES_PARENT_PID + winms marker.
    ledger = tmp_path / "spawn-ledger.json"
    fake = _fake_psutil({999: 50.0})
    env = {
        "HERMES_PARENT_PID": "888",
        "HERMES_PARENT_START_MARKER": "winms:1755689000123",
    }
    with patch.dict(sys.modules, {"psutil": fake}), \
         patch.dict(pi.os.environ, env, clear=False), \
         patch.object(pi.os.environ, "get", pi.os.environ.get), \
         patch.object(pi, "_ledger_path", return_value=ledger), \
         patch.object(pi.os, "getpid", return_value=999):
        pi.os.environ.pop(pi.SPAWN_ENV_VAR, None)
        pi.register_self("serve", project_root=Path("/x/install"))
    me = json.loads(ledger.read_text(encoding="utf-8"))[0]
    assert me["spawner_pid"] == 888
    assert me["spawner_create"] == pytest.approx(1755689000.123, abs=0.01)


def test_corrupt_ledger_quarantined_not_rewritten_blind(tmp_path):
    # #89298 contract: corruption is quarantined aside, never treated as [].
    ledger = tmp_path / "spawn-ledger.json"
    ledger.write_text("{ not json", encoding="utf-8")
    fake = _fake_psutil({999: 50.0})
    with patch.dict(sys.modules, {"psutil": fake}), \
         patch.object(pi, "_ledger_path", return_value=ledger), \
         patch.object(pi.os, "getpid", return_value=999):
        assert pi.register_self("serve", project_root=Path("/x/install")) is True
    parked = tmp_path / "spawn-ledger.json.corrupt"
    assert parked.exists()
    assert parked.read_text(encoding="utf-8") == "{ not json"
    entries = json.loads(ledger.read_text(encoding="utf-8"))
    assert [e["pid"] for e in entries] == [999]


def test_ledger_entries_filters_dead_reused_and_foreign(tmp_path):
    ledger = tmp_path / "spawn-ledger.json"
    entries = [
        _entry(100, 10.0),                                  # alive, matches
        _entry(200, 20.0),                                  # pid reused (create mismatch)
        _entry(300, 30.0),                                  # dead
        _entry(400, 40.0, install="ffffffffffff"),          # other install
    ]
    ledger.write_text(json.dumps(entries), encoding="utf-8")
    fake = _fake_psutil({100: 10.0, 200: 9999.0, 400: 40.0})
    with patch.dict(sys.modules, {"psutil": fake}), \
         patch.object(pi, "_ledger_path", return_value=ledger):
        live = pi.ledger_entries(project_root=Path("/x/install"))
    assert [e["pid"] for e in live] == [100]


@pytest.mark.platforms("posix")
def test_ledger_entries_excludes_a_killed_but_unreaped_process(tmp_path):
    """A zombie is dead even though it keeps its create_time until reaped: ``hermes update``
    books the stopped dashboard gone, then must not find it again as a pre-update survivor."""
    import psutil

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        created = psutil.Process(child.pid).create_time()
        child.terminate()
        deadline = time.monotonic() + 10
        while psutil.Process(child.pid).status() != psutil.STATUS_ZOMBIE:
            assert time.monotonic() < deadline, "child never became a zombie"
            time.sleep(0.05)
        ledger = tmp_path / "spawn-ledger.json"
        ledger.write_text(json.dumps([_entry(child.pid, created, purpose="dashboard")]), encoding="utf-8")
        with patch.object(pi, "_ledger_path", return_value=ledger):
            assert pi.ledger_entries(project_root=Path("/x/install")) == []
    finally:
        child.kill()
        child.wait()


def test_spawner_is_dead_tristate():
    fake = _fake_psutil({500: 5.0})
    with patch.dict(sys.modules, {"psutil": fake}):
        assert pi.spawner_is_dead(_entry(1, 1.0, spawner_pid=500, spawner_create=5.0)) is False
        assert pi.spawner_is_dead(_entry(1, 1.0, spawner_pid=600, spawner_create=6.0)) is True
        # PID reuse: recorded spawner create differs from live process → dead.
        assert pi.spawner_is_dead(_entry(1, 1.0, spawner_pid=500, spawner_create=999.0)) is True
        assert pi.spawner_is_dead(_entry(1, 1.0)) is None


# ---------------------------------------------------------------------------
# Updater rung: _ledger_reapable_backend_pids
# ---------------------------------------------------------------------------

def _holders(*pids):
    return [(p, "python.exe", f"python.exe -m hermes_cli.main --profile p{p} serve") for p in pids]


def test_updater_reaps_ledger_proven_orphans():
    from hermes_cli import update_cmd_windows

    entries = [
        _entry(200, 2.0, spawner_pid=700, spawner_create=7.0),   # spawner dead → reap
        _entry(201, 2.1, spawner_pid=500, spawner_create=5.0),   # spawner alive → keep
        _entry(202, 2.2, purpose="chat", spawner_pid=700, spawner_create=7.0),  # not reapable purpose
    ]
    fake = _fake_psutil({500: 5.0})
    with patch.dict(sys.modules, {"psutil": fake}), \
         patch.object(pi, "ledger_entries", return_value=entries), \
         patch.object(pi, "spawner_is_dead", wraps=pi.spawner_is_dead):
        assert update_cmd_windows._ledger_reapable_backend_pids(_holders(200, 201, 202, 203)) == [200]




def test_updater_ledger_rung_never_raises():
    from hermes_cli import update_cmd_windows

    with patch.object(pi, "ledger_entries", side_effect=RuntimeError("boom")):
        assert update_cmd_windows._ledger_reapable_backend_pids(_holders(200)) == []


def test_desktop_ssh_backend_spawn_shape_is_desktop_owned(monkeypatch):
    """Desktop's SSH spawn is ``env HERMES_DESKTOP=1 hermes serve --isolated ... --ssh-session-token-file F``
    with NO token env var (its tests assert the var name never appears on the wire). Missing that
    shape made the SSH child claim ROLE_SERVE on the remote host (the #119824 shape there)."""
    monkeypatch.setenv("HERMES_DESKTOP", "1")
    monkeypatch.delenv("HERMES_DASHBOARD_SESSION_TOKEN", raising=False)
    ssh_argv = ["serve", "--isolated", "--host", "127.0.0.1", "--port", "0",
                "--ssh-session-token-file", "/home/u/.hermes/desktop-ssh/abc.token"]

    assert pi.is_desktop_owned_backend(ssh_argv) is True
    monkeypatch.setattr(sys, "argv", ["hermes", *ssh_argv])
    assert pi.is_desktop_owned_backend() is True
    # The bare inherited flag (a Desktop terminal pane running `hermes serve`) is still not ownership.
    assert pi.is_desktop_owned_backend(["serve", "--host", "127.0.0.1", "--port", "0"]) is False


# ---------------------------------------------------------------------------
# Host-reclaim rung: reap_orphaned_backend_owner (#121964)
# ---------------------------------------------------------------------------

def _reap(entry_pid=555, create=55.0, procs=None, kill_fn=None, **entry_kw):
    """Run the reclaim predicate with a faked psutil world; returns (result, kills)."""
    entry = _entry(entry_pid, create, **entry_kw)
    kills = []
    fake = _fake_psutil({} if procs is None else procs)
    with patch.dict(sys.modules, {"psutil": fake}), \
         patch.object(pi, "ledger_entries", return_value=[entry]):
        result = pi.reap_orphaned_backend_owner(
            entry_pid, create, kill_fn=(kills.append if kill_fn is None else kill_fn))
    return result, kills


def test_reclaim_reaps_dead_spawner_owner():
    result, kills = _reap(spawner_pid=700, spawner_create=7.0, procs={555: 55.0})
    assert result == 555
    assert kills == [555]


def test_reclaim_spares_live_spawner_owner():
    result, kills = _reap(spawner_pid=500, spawner_create=5.0, procs={555: 55.0, 500: 5.0})
    assert result is None
    assert kills == []


def test_reclaim_spares_unprovable_spawner():
    # Spawner probe itself fails (permission): unprovable means never touch.
    import types

    from unittest.mock import MagicMock

    def _process(pid):
        if pid == 500:
            raise PermissionError(pid)
        proc = MagicMock()
        proc.create_time.return_value = 55.0
        return proc

    fake = types.SimpleNamespace(Process=_process, NoSuchProcess=_FakeNoSuchProcess)
    with patch.dict(sys.modules, {"psutil": fake}), \
         patch.object(pi, "ledger_entries",
                      return_value=[_entry(555, 55.0, spawner_pid=500, spawner_create=5.0)]):
        assert pi.reap_orphaned_backend_owner(555, 55.0, kill_fn=lambda pid: None) is None


def test_reclaim_reaps_null_spawner_orphan_to_init():
    from hermes_cli import dashboard_procs

    with patch.object(dashboard_procs, "_process_ppid", return_value=1), \
         patch.object(dashboard_procs, "_lock_owned_serve_pids", return_value=set()):
        # Ancient orphan: create_time far past vs real clock → past the lock-write grace.
        result, kills = _reap(procs={555: 1000.0}, create=1000.0)
    assert result == 555
    assert kills == [555]


def test_reclaim_spares_null_spawner_with_live_parent():
    from hermes_cli import dashboard_procs

    with patch.object(dashboard_procs, "_process_ppid", return_value=1234):
        result, kills = _reap(procs={555: 55.0})
    assert result is None
    assert kills == []


def test_reclaim_spares_lock_claimed_orphan():
    """A valid backend.lock.json claims the PID: another session owns it, never kill."""
    from hermes_cli import dashboard_procs

    with patch.object(dashboard_procs, "_process_ppid", return_value=1), \
         patch.object(dashboard_procs, "_lock_owned_serve_pids", return_value={555}):
        result, kills = _reap(procs={555: 1000.0}, create=1000.0)
    assert result is None
    assert kills == []


def test_reclaim_spares_interactive_purposes_and_self():
    result, kills = _reap(purpose="chat", spawner_pid=700, spawner_create=7.0,
                          procs={555: 55.0})
    assert (result, kills) == (None, [])
    with patch.object(pi.os, "getpid", return_value=555):
        result, kills = _reap(spawner_pid=700, spawner_create=7.0, procs={555: 55.0})
    assert (result, kills) == (None, [])


def test_reclaim_ignores_unknown_pid_and_never_raises():
    with patch.dict(sys.modules, {"psutil": _fake_psutil({555: 55.0})}), \
         patch.object(pi, "ledger_entries", return_value=[_entry(555, 55.0)]):
        assert pi.reap_orphaned_backend_owner(999, 9.0, kill_fn=lambda pid: None) is None
    with patch.object(pi, "ledger_entries", side_effect=RuntimeError("boom")):
        assert pi.reap_orphaned_backend_owner(555, 55.0, kill_fn=lambda pid: None) is None
