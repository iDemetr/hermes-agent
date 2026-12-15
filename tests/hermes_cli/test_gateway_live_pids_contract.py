"""``gateway_windows._live_gateway_pids`` probes the profile's contract home, never a sibling scan.

Scoped probes resolve the layout's ``runtime/gateway.pid`` against the profile home; unscoped probes are the fleet scan with ``pid_filter`` applied.
"""

from __future__ import annotations

import json
from pathlib import Path

from gateway import status
import hermes_cli.gateway as gw
from hermes_cli.gateway_windows import _live_gateway_pids


def _seed_record(home: Path, *, stamp_home: Path, argv: list[str]) -> Path:
    pid_path = gw._pid_file(home)
    pid_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "pid": 4242,
        "kind": "hermes-gateway",
        "argv": argv,
        "start_time": 123,
        "hermes_home": str(Path(stamp_home).resolve()),
    }
    pid_path.write_text(json.dumps(record))
    pid_path.with_name("gateway.lock").write_text(json.dumps(record))
    return pid_path


def _patch_live_process(monkeypatch, *, argv: list[str]) -> None:
    monkeypatch.setattr(status, "is_gateway_runtime_lock_active", lambda lock: True)
    monkeypatch.setattr(status, "_pid_exists", lambda pid: True)
    monkeypatch.setattr(status, "_get_process_start_time", lambda pid: 123)
    monkeypatch.setattr(status, "_read_process_cmdline", lambda pid: " ".join(argv))


def test_scoped_probe_finds_a_live_gateway_at_the_contract_path(tmp_path, monkeypatch):
    home = tmp_path / "profiles" / "wiki"
    home.mkdir(parents=True)
    argv = ["python", "-m", "hermes_cli.main", "gateway", "--profile", "wiki"]
    pid_path = _seed_record(home, stamp_home=home, argv=argv)
    _patch_live_process(monkeypatch, argv=argv)

    assert pid_path == home / "runtime" / "gateway.pid"
    assert _live_gateway_pids(home=home) == [4242]


def test_scoped_probe_refuses_a_record_that_names_the_pid_files_own_parent(tmp_path, monkeypatch):
    """A record must name the profile home, never the directory the file happens to live in."""
    home = tmp_path / "profiles" / "wiki"
    home.mkdir(parents=True)
    argv = ["python", "-m", "hermes_cli.main", "gateway", "run", "--replace"]
    pid_path = _seed_record(home, stamp_home=home / "runtime", argv=argv)
    _patch_live_process(monkeypatch, argv=argv)

    assert _live_gateway_pids(home=home) == []
    assert pid_path.exists()
    assert pid_path.with_name("gateway.lock").exists()


def test_scoped_probe_never_lets_the_fleet_scan_vouch_for_one_profile(tmp_path, monkeypatch):
    home = tmp_path / "profiles" / "wiki"
    home.mkdir(parents=True)
    monkeypatch.setattr(status, "is_gateway_runtime_lock_active", lambda lock: False)
    monkeypatch.setattr(gw, "find_gateway_pids", lambda **_kw: [9999])

    assert _live_gateway_pids(home=home) == []


def test_unscoped_probe_passes_all_profiles_and_applies_the_filter(monkeypatch):
    seen: dict[str, bool] = {}

    def _find(all_profiles: bool = False) -> list[int]:
        seen["all_profiles"] = all_profiles
        return [4242, 4343]

    monkeypatch.setattr(gw, "find_gateway_pids", _find)

    assert _live_gateway_pids(all_profiles=True, pid_filter=lambda pids: [p for p in pids if p == 4242]) == [4242]
    assert seen["all_profiles"] is True
