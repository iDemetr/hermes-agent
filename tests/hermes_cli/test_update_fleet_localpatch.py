"""The post-update multiplex auto-migration is deferred on installs carrying local patches.

Our fork moves the default profile to ``<root>/profiles/default`` (plus a desktop runtime
fallback and a rewind port). The auto-migration that ``hermes update`` runs when the fleet
turns healthy installs and STARTS the default gateway from the code it just pulled - which,
before the patches are restored, writes the pre-move layout back into the data root. The
deferral is keyed on a marker file in the data root, so a marker-less install (and every
upstream test of this pipeline) keeps stock behaviour.
"""

from __future__ import annotations

from contextlib import nullcontext

import pytest

from hermes_cli import update_cmd, update_cmd_fleet, update_cmd_fleet_verify, update_cmd_fleet_localpatch as localpatch


def _call_verify(monkeypatch, migrated, *, state="current"):
    """Drive ``_verify_fleet_after_update`` down the healthy tail, recording the migration call."""
    restart = update_cmd_fleet._GatewayRestartOutcome(
        incomplete=False, phase_errors=[], pre_restart_gateway_pids=[1234],
        restarted_services=["hermes-gateway"], failed_or_stale_units=[],
        relaunched_profiles=[], externally_supervised_profiles=[], killed_pids=set(),
    )
    snapshot = [{"profile": "default", "pid": 1234, "state": state}]
    monkeypatch.setattr(update_cmd_fleet_verify, "_print_legacy_units_warning", lambda: None)
    monkeypatch.setattr(update_cmd, "_surviving_pre_update_serve_runtimes", lambda plan: [])
    monkeypatch.setattr(update_cmd_fleet_verify, "_collect_fleet_snapshot", lambda o, rows: snapshot)
    monkeypatch.setattr(
        "hermes_cli.gateway_migrate.maybe_auto_migrate_after_update",
        lambda: migrated.append(True),
    )
    monkeypatch.setattr(
        "hermes_cli.update_host_obligation.mark_host_restart_completed", lambda sha: None)
    update_cmd_fleet_verify._verify_fleet_after_update(
        restart, _pre_update_plan=None, _windows_gateway_resume=None, update_complete=True,
    )
    return restart


def test_marker_absent_keeps_stock_auto_migration(monkeypatch):
    """No marker = stock install: the fold still runs (upstream contract)."""
    migrated = []
    _call_verify(monkeypatch, migrated)
    assert migrated == [True], "auto-migration must still run on a marker-less install"


def test_marker_defers_auto_migration(monkeypatch, tmp_path, capsys):
    """A marker in the data root defers the fold and says so; nothing is installed/started."""
    monkeypatch.setattr(localpatch, "root_marker_path", lambda: tmp_path / "local-patches.stamp")
    monkeypatch.setattr(localpatch, "marker_path", lambda home=None: tmp_path / "home.stamp")
    (tmp_path / "local-patches.stamp").write_text("local patches\n", encoding="utf-8")

    migrated = []
    _call_verify(monkeypatch, migrated)
    assert migrated == [], "auto-migration must not run while the marker is present"
    assert "deferred" in capsys.readouterr().out


def test_marker_at_profile_home_also_defers(monkeypatch, tmp_path):
    """Root marker absent but the profile-home marker present: still deferred."""
    monkeypatch.setattr(localpatch, "root_marker_path", lambda: tmp_path / "absent.stamp")
    monkeypatch.setattr(localpatch, "marker_path", lambda home=None: tmp_path / "home.stamp")
    (tmp_path / "home.stamp").write_text("local patches\n", encoding="utf-8")

    migrated = []
    _call_verify(monkeypatch, migrated)
    assert migrated == []


def test_write_marker_is_idempotent_and_lands_on_both(tmp_path, monkeypatch):
    monkeypatch.setattr(localpatch, "root_marker_path", lambda: tmp_path / "r.stamp")
    monkeypatch.setattr(localpatch, "marker_path", lambda home=None: tmp_path / "h.stamp")
    localpatch.write_marker("note")
    localpatch.write_marker("note")
    assert (tmp_path / "r.stamp").is_file() and (tmp_path / "h.stamp").is_file()
    assert localpatch.local_patches_present() is True


def test_local_patches_present_is_false_without_marker(monkeypatch, tmp_path):
    monkeypatch.setattr(localpatch, "root_marker_path", lambda: tmp_path / "r.stamp")
    monkeypatch.setattr(localpatch, "marker_path", lambda home=None: tmp_path / "h.stamp")
    assert localpatch.local_patches_present() is False


def test_both_marker_paths_carry_the_marker_name():
    """Smoke: root and profile-home resolvers agree on the file the guard reads."""
    root, home = localpatch.root_marker_path(), localpatch.marker_path()
    assert root.name == home.name == localpatch.MARKER_NAME
    assert root.is_absolute() and home.is_absolute()
