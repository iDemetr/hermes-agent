"""PART A: the ``.env`` contract in the gateway/TUI/ACP readers.

``hermes_home_layout.PROFILE_ROOT_ENTRIES`` moved ``.env`` to ``state/.env``.
``hermes_constants.default_env_path_for(home)`` / ``get_env_path()`` is the one
ladder: a POPULATED ``state/.env`` wins, and the root spelling still serves a
home nobody has migrated. A reader that joins ``".env"`` onto its home bypasses
that ladder, so on a migrated home it silently reads an empty env.

``gateway/platform_activation._env_names`` is the highest-risk site: it decides
which deferred platform adapters the gateway imports, from a PROFILE home it is
handed. Both directions are pinned on purpose — a migrated profile must read
``state/.env``, an un-migrated one must keep reading the root copy.
"""

from __future__ import annotations

from pathlib import Path

import pytest


def _write(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_platform_activation_resolves_the_env_contract(tmp_path, monkeypatch):
    from gateway.platform_activation import _env_names

    home = tmp_path / "profile"
    _write(home / "state" / ".env", "MIGRATED_ONLY_MARKER=1\n")
    _write(home / ".env", "ROOT_ONLY_MARKER=1\n")
    legacy = tmp_path / "profile-unmigrated"
    _write(legacy / ".env", "LEGACY_ONLY_MARKER=1\n")
    for name in ("MIGRATED_ONLY_MARKER", "ROOT_ONLY_MARKER", "LEGACY_ONLY_MARKER"):
        monkeypatch.delenv(name, raising=False)

    names = _env_names(home)
    assert "MIGRATED_ONLY_MARKER" in names
    assert "ROOT_ONLY_MARKER" not in names, "a populated state/.env is the file that counts"

    legacy_names = _env_names(legacy)
    assert "LEGACY_ONLY_MARKER" in legacy_names, "an un-migrated home still reads its root .env"
    assert "MIGRATED_ONLY_MARKER" not in legacy_names
