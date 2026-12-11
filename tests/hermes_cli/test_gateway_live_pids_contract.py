"""``gateway_windows._live_gateway_pids`` asks the profile's CONTRACT home, and asks only it.

The readiness poll that decides whether a spawn succeeded has two modes, and the difference is
load-bearing:

* scoped (``home=``): a per-profile spawn must be vouched for by THAT profile's identity files.
  The layout contract places ``gateway.pid``/``gateway.lock`` under ``<home>/runtime/``, so the
  probe resolves the path through the layout and passes ``expected_home=home`` — the file's parent
  is ``<home>/runtime``, and a record compared against it reads the profile's own live gateway as
  another profile's (the #106406 class the sibling contract test pins for
  ``find_profile_gateway_processes``).
* unscoped: the process-table discovery for the active profile or the whole fleet, with the
  caller's ``pid_filter`` applied on top.

A still-running SIBLING must never vouch for a per-profile spawn (#110959), which is why the scoped
mode must not fall back to the fleet scan when its own identity files are quiet.
"""

from __future__ import annotations

import json
from pathlib import Path

from gateway import status
import hermes_cli.gateway as gw
from hermes_cli.gateway_windows import _live_gateway_pids


def _seed_record(home: Path, *, stamp_home: Path, argv: list[str]) -> Path:
    """Write a live-looking gateway identity pair through the contract path.

    The path comes from ``hermes_cli.gateway._pid_file`` (the single PID-file owner), so this
    fixture follows a relocation with production instead of hardcoding ``runtime/``.
    """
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
    """The record sits under ``<home>/runtime/``; the probe must look THERE, not at the root.

    Red-before: joining ``gateway.pid`` onto the home root (the pre-contract spelling) reads no
    lock, no record, and reports a running gateway as absent.
    """
    home = tmp_path / "profiles" / "wiki"
    home.mkdir(parents=True)
    argv = ["python", "-m", "hermes_cli.main", "gateway", "--profile", "wiki"]
    pid_path = _seed_record(home, stamp_home=home, argv=argv)
    _patch_live_process(monkeypatch, argv=argv)

    assert pid_path == home / "runtime" / "gateway.pid"
    assert _live_gateway_pids(home=home) == [4242]


def test_scoped_probe_refuses_a_record_that_names_the_pid_files_own_parent(tmp_path, monkeypatch):
    """A record must name the PROFILE home, never the directory the file happens to live in.

    The mistake this pins: deriving the probed home from ``pid_path.parent``. On a contract-path
    home that is ``<home>/runtime``, so a record handed down from an older launcher — or one whose
    ``hermes_home`` was stamped with the file's directory — is adopted as this profile's gateway.
    The correct answer is no PID, and the poll must not unlink another identity's files.
    """
    home = tmp_path / "profiles" / "wiki"
    home.mkdir(parents=True)
    argv = ["python", "-m", "hermes_cli.main", "gateway", "run", "--replace"]
    pid_path = _seed_record(home, stamp_home=home / "runtime", argv=argv)
    _patch_live_process(monkeypatch, argv=argv)

    assert _live_gateway_pids(home=home) == []
    assert pid_path.exists()
    assert pid_path.with_name("gateway.lock").exists()


def test_scoped_probe_never_lets_the_fleet_scan_vouch_for_one_profile(tmp_path, monkeypatch):
    """A quiet profile home answers ``[]`` even when a sibling's gateway is running (#110959)."""
    home = tmp_path / "profiles" / "wiki"
    home.mkdir(parents=True)
    monkeypatch.setattr(status, "is_gateway_runtime_lock_active", lambda lock: False)
    monkeypatch.setattr(gw, "find_gateway_pids", lambda **_kw: [9999])

    assert _live_gateway_pids(home=home) == []


def test_unscoped_probe_passes_all_profiles_and_applies_the_filter(monkeypatch):
    """Without a scoped home the probe IS the fleet scan: the flag reaches it and the filter wins."""
    seen: dict[str, bool] = {}

    def _find(all_profiles: bool = False) -> list[int]:
        seen["all_profiles"] = all_profiles
        return [4242, 4343]

    monkeypatch.setattr(gw, "find_gateway_pids", _find)

    assert _live_gateway_pids(all_profiles=True, pid_filter=lambda pids: [p for p in pids if p == 4242]) == [4242]
    assert seen["all_profiles"] is True
