"""Service/task naming for the moved default profile.

The built-in ``default`` profile lives at ``<root>/profiles/default`` on every
root (platform-native, Docker, custom). It keeps the bare service name
(``hermes-gateway`` / ``Hermes_Gateway``) instead of gaining a ``-default``
suffix, so the move under ``profiles/`` never renames existing installs'
units/tasks. A bare custom root (no profile there anymore) still hashes like
any foreign home.

Kept in its own file (rather than ``test_gateway_service.py``) because that
module import-skips ``pwd``/``grp`` and never runs on Windows — while this
behavior matters most for Windows Scheduled Tasks.
"""

from __future__ import annotations

from pathlib import Path

import hermes_cli.gateway as gateway_cli


def test_default_on_custom_root_keeps_bare_service_name(tmp_path, monkeypatch):
    custom_root = tmp_path / "custom"
    (custom_root / "profiles" / "default").mkdir(parents=True)
    (custom_root / "profiles" / "coder").mkdir(parents=True)
    (custom_root / "profiles" / "coder" / "config.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("HERMES_HOME", raising=False)

    from hermes_constants import get_default_hermes_root, profile_name_for_home

    monkeypatch.setenv("HERMES_HOME", str(custom_root / "profiles" / "default"))
    assert profile_name_for_home(custom_root / "profiles" / "default") == "default"
    assert get_default_hermes_root() == custom_root
    assert gateway_cli.get_service_name() == "hermes-gateway"

    monkeypatch.setenv("HERMES_HOME", str(custom_root / "profiles" / "coder"))
    assert gateway_cli.get_service_name() == "hermes-gateway-coder"


def test_bare_custom_root_still_hashes(tmp_path, monkeypatch):
    """A bare custom root hosts no profile: it keeps a foreign hash suffix,
    never the bare name (the temp-harness guard in ``_profile_suffix``)."""
    custom_root = tmp_path / "custom"
    custom_root.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setenv("HERMES_HOME", str(custom_root))

    name = gateway_cli.get_service_name()
    assert name != "hermes-gateway"
    assert name.startswith("hermes-gateway-")
