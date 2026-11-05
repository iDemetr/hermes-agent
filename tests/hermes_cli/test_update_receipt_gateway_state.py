"""Naive readers of ``gateway_state.json`` must go through the home-layout resolver.

A migrated home keeps the file at ``<home>/state/gateway_state.json``; a
root-spelled read (``home / "gateway_state.json"``) silently returns an empty
record. These tests pin the update-receipt code paths to the resolver.
"""

import json
import os
from pathlib import Path

import hermes_cli.update_receipt as ur


REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_state(home: Path, relative: str, record: dict) -> None:
    path = home / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding="utf-8")


def _setup_collect(monkeypatch, tmp_path, record, *, migrated: bool):
    home = tmp_path / "profile"
    home.mkdir(exist_ok=True)
    monkeypatch.setattr(
        "hermes_cli.version_info.get_code_identity",
        lambda refresh=False: {"sha": "HEADSHA", "version": "1.0"},
    )
    monkeypatch.setattr("hermes_cli.profiles._get_default_hermes_home", lambda: home)
    monkeypatch.setattr(
        "hermes_cli.profiles._get_profiles_root", lambda: tmp_path / "no-profiles"
    )
    monkeypatch.setattr("gateway.control_socket.identify_gateway", lambda h, **k: None)
    relative = "state/gateway_state.json" if migrated else "gateway_state.json"
    _write_state(home, relative, record)
    return home


def test_gateway_code_root_reads_migrated_state_path(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()
    record = {"pid": 424242, "argv": [str(Path(__file__).resolve())]}
    _write_state(home, "state/gateway_state.json", record)

    assert ur._gateway_code_root(424242, home) == REPO_ROOT


def test_gateway_code_root_reads_legacy_state_path(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()
    record = {"pid": 424242, "argv": [str(Path(__file__).resolve())]}
    _write_state(home, "gateway_state.json", record)

    assert ur._gateway_code_root(424242, home) == REPO_ROOT


def test_collect_fleet_versions_reads_migrated_state_path(monkeypatch, tmp_path):
    pid = os.getpid()
    record = {
        "pid": pid,
        "gateway_state": "running",
        "code_sha": "HEADSHA",
        "kind": "hermes-gateway",
    }
    _setup_collect(monkeypatch, tmp_path, record, migrated=True)
    monkeypatch.setattr("gateway.status.live_gateway_pid_for_home", lambda h: pid)

    fleet = ur.collect_fleet_versions()

    assert len(fleet) == 1
    assert fleet[0]["pid"] == pid
    assert fleet[0]["state"] == "current"


def test_collect_fleet_versions_reads_legacy_state_path(monkeypatch, tmp_path):
    pid = os.getpid()
    record = {
        "pid": pid,
        "gateway_state": "running",
        "code_sha": "HEADSHA",
        "kind": "hermes-gateway",
    }
    _setup_collect(monkeypatch, tmp_path, record, migrated=False)
    monkeypatch.setattr("gateway.status.live_gateway_pid_for_home", lambda h: pid)

    fleet = ur.collect_fleet_versions()

    assert len(fleet) == 1
    assert fleet[0]["pid"] == pid
    assert fleet[0]["state"] == "current"