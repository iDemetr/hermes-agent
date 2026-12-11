"""Two-case contract for tools.browser_use_cli._workspace_dir (patch/b3-home-layout).

The workspace base must resolve through get_hermes_cache_path("browser-use")
(like tools.browser_lightpanda._state_dir), not a hardcoded cache join, so a
populated legacy <home>/browser-use/ wins on an unmigrated home while a migrated
home uses the declared cache/browser-use row.
"""

from __future__ import annotations

import hermes_home_layout as layout
from tools import browser_use_cli as bu_cli


def _declared_base(home) -> object:
    resolved = layout.classify(layout.PROFILE, "browser-use")
    assert resolved is not None
    return home / resolved[1]


def test_workspace_dir_follows_populated_legacy_copy(tmp_path, monkeypatch):
    home = tmp_path / "home-legacy"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("BH_AGENT_WORKSPACE", raising=False)
    legacy = home / "browser-use"
    legacy.mkdir()
    (legacy / "carried-over").write_text("x", encoding="utf-8")

    got = bu_cli._workspace_dir(None)

    assert got == str(legacy / "workspace" / "default")


def test_workspace_dir_uses_declared_row_on_migrated_home(tmp_path, monkeypatch):
    home = tmp_path / "home-migrated"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("BH_AGENT_WORKSPACE", raising=False)

    got = bu_cli._workspace_dir(None)

    assert got == str(_declared_base(home) / "workspace" / "default")


def test_workspace_dir_ignores_empty_legacy_dir(tmp_path, monkeypatch):
    home = tmp_path / "home-empty-legacy"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("BH_AGENT_WORKSPACE", raising=False)
    (home / "browser-use").mkdir()

    got = bu_cli._workspace_dir(None)

    assert got == str(_declared_base(home) / "workspace" / "default")
