"""Profile changes must reach a live multiplexer, and a failed rescan must be visible (TD-32).

The rescan helper is the one seam create, delete and rename use. No live default gateway is a
normal answer, not a failure; a control-socket error is a failure the operator has to see.
"""

import logging
from pathlib import Path

import pytest

import hermes_cli.gateway_multiplex_served as served
from hermes_cli import profiles


@pytest.fixture()
def profile_env(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    default_home = tmp_path / ".hermes" / "profiles" / "default"
    default_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HERMES_HOME", str(default_home))
    return tmp_path


def test_failed_rescan_is_visible_and_never_raises(monkeypatch, caplog):
    monkeypatch.setattr(served, "live_default_gateway_pid", lambda: 4242)

    def _fail(*_args, **_kwargs):
        raise RuntimeError("control socket refused")

    monkeypatch.setattr("gateway.control_socket.rescan_gateway_profiles", _fail)
    with caplog.at_level(logging.WARNING, logger=served.logger.name):
        assert served.notify_multiplexer_profiles_changed("coder") is None
    assert any(rec.levelno >= logging.WARNING and "coder" in rec.message for rec in caplog.records)


def test_no_live_gateway_never_calls_rescan(monkeypatch):
    monkeypatch.setattr(served, "live_default_gateway_pid", lambda: None)

    def _unexpected(*_args, **_kwargs):
        raise AssertionError("rescan must not be called")

    monkeypatch.setattr("gateway.control_socket.rescan_gateway_profiles", _unexpected)
    assert served.notify_multiplexer_profiles_changed("coder") is None


def test_create_and_delete_each_notify_once(profile_env, monkeypatch):
    notified = []
    monkeypatch.setattr(profiles, "_notify_multiplexer", notified.append)
    profiles.create_profile("coder", no_alias=True)
    profiles.delete_profile("coder", yes=True)
    assert notified == ["coder", "coder"]
