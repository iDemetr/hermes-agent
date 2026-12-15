"""``.env`` resolves new-first: a populated ``state/.env``, else the root spelling.

A fresh home resolves the root so identity detection matches what ``hermes setup`` writes; an empty
``state/.env`` defines no keys and falls through.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import hermes_constants
from hermes_cli.config import get_env_path as cli_get_env_path


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "hermes-home"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    return root


def _write_env(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_the_two_resolvers_are_one_resolver(home):
    """``hermes_cli.config.get_env_path`` answers the same path as ``hermes_constants.get_env_path``."""
    _write_env(home / "state" / ".env", "OPENROUTER_API_KEY=from-state\n")

    assert hermes_constants.get_env_path() == home / "state" / ".env"
    assert cli_get_env_path() == hermes_constants.get_env_path()


def test_a_relocated_home_reads_and_writes_the_new_spelling(home):
    """A relocated home reads and writes ``state/.env``; a root copy does not shadow it."""
    _write_env(home / "state" / ".env", "OPENROUTER_API_KEY=from-state\n")
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    from hermes_cli.config import load_env, save_env_value

    assert load_env()["OPENROUTER_API_KEY"] == "from-state"

    save_env_value("ANTHROPIC_API_KEY", "rotated")
    rotated = (home / "state" / ".env").read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY=rotated" in rotated
    assert "from-root" in (home / ".env").read_text(encoding="utf-8"), "the root copy is not the writer's target"


def test_a_fresh_home_writes_the_identity_marker_spelling(home):
    """A fresh home resolves the ROOT spelling, so a first ``hermes setup`` writes the identity marker."""
    assert not (home / "state").exists()

    from hermes_cli.config import save_env_value

    assert hermes_constants.get_env_path() == home / ".env"

    save_env_value("OPENROUTER_API_KEY", "fresh")
    assert "OPENROUTER_API_KEY=fresh" in (home / ".env").read_text(encoding="utf-8")
    assert not (home / "state" / ".env").exists()


def test_an_empty_new_copy_does_not_hide_a_populated_root_copy(home):
    """An empty ``state/.env`` falls through to a populated root copy."""
    _write_env(home / "state" / ".env", "")
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    from hermes_cli.config import load_env

    assert hermes_constants.get_env_path() == home / ".env"
    assert load_env()["OPENROUTER_API_KEY"] == "from-root"


def test_an_empty_copy_reads_as_no_secrets_wherever_it_sits(home):
    """An empty ``.env`` contributes no keys and claims no identity, whichever spelling it sits at."""
    from hermes_cli.config import load_env

    _write_env(home / ".env", "")
    assert hermes_constants.get_env_path() == home / ".env"
    assert load_env() == {}

    (home / ".env").unlink()
    _write_env(home / "state" / ".env", "")
    assert hermes_constants.get_env_path() == home / ".env", "an empty new copy is not the writer's target"
    assert load_env() == {}
    assert not hermes_constants.named_profile_has_servable_identity(home)


def test_per_home_resolver_prefers_a_populated_state_copy(tmp_path):
    """The per-home twin prefers a populated ``state/.env`` for a home a migration pass moved."""
    home = tmp_path / "named"
    _write_env(home / "state" / ".env", "OPENROUTER_API_KEY=from-state\n")
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    assert hermes_constants.default_env_path_for(home) == home / "state" / ".env"
    assert hermes_constants.default_env_path_for(str(home)) == home / "state" / ".env"


def test_per_home_resolver_falls_back_to_the_root_copy(tmp_path):
    """A named home no migration pass has moved keeps the root spelling it has always used."""
    home = tmp_path / "named"
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    assert hermes_constants.default_env_path_for(home) == home / ".env"


def test_per_home_resolver_empty_state_copy_falls_through(tmp_path):
    """The credential-wipe guard through the per-home twin: an empty ``state/.env`` falls through."""
    home = tmp_path / "named"
    _write_env(home / "state" / ".env", "")
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    assert hermes_constants.default_env_path_for(home) == home / ".env"


def test_per_home_resolver_fresh_home_resolves_the_root_spelling(tmp_path):
    """A fresh named home (neither copy) resolves the ROOT spelling."""
    home = tmp_path / "named"
    home.mkdir()

    assert hermes_constants.default_env_path_for(home) == home / ".env"


def test_per_home_resolver_agrees_with_the_ambient_resolver(home):
    """The per-home twin and ``get_env_path()`` cannot disagree for the ambient home."""
    _write_env(home / "state" / ".env", "OPENROUTER_API_KEY=from-state\n")

    assert hermes_constants.default_env_path_for(home) == hermes_constants.get_env_path()
