"""``hermes gateway list`` renders the three states a profile's gateway can be in.

The operator-facing half of the same question ``_live_gateway_pids`` answers for the readiness poll.
A profile is shown as running with its PID, as served by the default multiplexer (its own PID file
is quiet but the multiplexer ticks it), or as not running — and "not running" profiles are never
probed. The PID the line prints is read from the profile's CONTRACT home (``runtime/gateway.pid``),
the same file the scoped readiness probe reads, so the two can never disagree about a live gateway.
"""

from __future__ import annotations

import io
from contextlib import redirect_stdout
from types import SimpleNamespace

from gateway import status
import hermes_cli.gateway as gw


def _profiles(monkeypatch, profiles):
    """Stand in for ``list_profiles``: ``_gateway_list`` imports both names at call time."""
    monkeypatch.setattr("hermes_cli.profiles.list_profiles", lambda: profiles)
    monkeypatch.setattr("hermes_cli.profiles.get_active_profile_name", lambda: profiles[0].name if profiles else None)


def _render() -> list[str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        gw._gateway_list()
    return buf.getvalue().splitlines()


def test_list_prints_the_pid_of_a_running_profile(tmp_path, monkeypatch):
    wiki, ops = tmp_path / "profiles" / "wiki", tmp_path / "profiles" / "ops"
    _profiles(
        monkeypatch,
        [
            SimpleNamespace(name="wiki", path=wiki, gateway_running=True),
            SimpleNamespace(name="ops", path=ops, gateway_running=False),
        ],
    )
    seen: list = []

    def _running_pid(path, *, cleanup_stale=True, expected_home=None):
        seen.append((path, expected_home))
        return 4242

    monkeypatch.setattr(status, "get_running_pid", _running_pid)

    lines = _render()

    assert lines[0] == "Gateways:"
    assert "✓ wiki (current)" in lines[1]
    assert "— PID 4242" in lines[1]
    # The PID line is read from the profile's contract home, and the record is validated against
    # the profile home itself (the file's parent is ``runtime/``, not the home).
    assert seen == [(wiki / "runtime" / "gateway.pid", wiki)]
    assert "✗ ops" in lines[2]
    assert "— not running" in lines[2]


def test_list_names_the_multiplexer_for_a_profile_whose_own_pid_file_is_quiet(tmp_path, monkeypatch):
    """A served named profile has no PID of its own; saying "not running" would be a lie."""
    beta = tmp_path / "profiles" / "beta"
    _profiles(monkeypatch, [SimpleNamespace(name="beta", path=beta, gateway_running=True)])
    monkeypatch.setattr(status, "get_running_pid", lambda *_a, **_kw: None)
    monkeypatch.setattr(gw, "named_profile_served_by_running_multiplexer", lambda name: name == "beta")

    lines = _render()

    assert "✓ beta (current)" in lines[1]
    assert "— served by the default multiplexer" in lines[1]
    assert "PID" not in lines[1]


def test_list_never_probes_a_stopped_profile(tmp_path, monkeypatch):
    """Neither the PID file nor the multiplexer lookup is consulted for a stopped profile."""
    ops = tmp_path / "profiles" / "ops"
    _profiles(monkeypatch, [SimpleNamespace(name="ops", path=ops, gateway_running=False)])
    monkeypatch.setattr(
        status, "get_running_pid", lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("probed a stopped profile"))
    )
    monkeypatch.setattr(
        gw,
        "named_profile_served_by_running_multiplexer",
        lambda _name: (_ for _ in ()).throw(AssertionError("asked the multiplexer about a stopped profile")),
    )

    lines = _render()

    assert "✗ ops (current)" in lines[1]
    assert "— not running" in lines[1]


def test_list_says_so_when_there_are_no_profiles(monkeypatch):
    _profiles(monkeypatch, [])

    assert _render() == ["No profiles found."]
