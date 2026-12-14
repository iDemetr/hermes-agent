"""PART A: the ``.env`` contract in the gateway/TUI/ACP readers.

``.env`` moved to ``state/.env`` with a ladder: a populated ``state/.env`` wins and an unmigrated
home keeps its root copy. A reader joining ``".env"`` bypasses the ladder and reads an empty env.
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
