"""The secrets file resolves new-first: ``state/.env`` when a populated copy is there, the root
spelling when it is not — and the two resolvers that answer "where is ``.env``" cannot disagree.

``.env`` relocates to ``state/`` per its ``PROFILE_ROOT_ENTRIES`` row; readers use the new->legacy ladder, root served until migration moves it. These tests pin the three states a home can be in while that is true:

* migrated (a populated ``state/`` copy) — read and written there;
* not migrated (only the root copy) — unchanged behaviour, which is the whole point of a fallback;
* fresh (neither copy) — the ROOT spelling, because ``hermes setup`` writing ``state/.env`` would
  leave ``_PROFILE_IDENTITY_MARKERS`` and every home probe looking at a file nobody created.

``.env`` also differs from ``auth.json`` in one way the ladder has to answer for, and it is the
reason this is not a copy of the auth-store ladder: an EMPTY ``.env`` is a state Hermes itself
produces (all a crashed ``hermes profile create`` leaves behind — the whole reason
``named_profile_has_servable_identity`` exists) and it defines no keys. So the new spelling is only
authoritative when it carries something: an empty ``state/.env`` must fall through to the root
rather than shadow a populated ``.env`` behind nothing. The last two tests hold both directions of
that, and the first holds the delegation that keeps one resolver per question.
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
    """``hermes_cli.config.get_env_path`` is the name ~30 callers bind, and it used to be a second
    copy of the same line. Two resolvers that can answer differently is exactly the drift this
    ladder exists to prevent, so the CLI name has to follow the constants one wherever the ladder
    points — including at the destination it has never pointed at before."""
    _write_env(home / "state" / ".env", "OPENROUTER_API_KEY=from-state\n")

    assert hermes_constants.get_env_path() == home / "state" / ".env"
    assert cli_get_env_path() == hermes_constants.get_env_path()


def test_a_relocated_home_reads_and_writes_the_new_spelling(home):
    """A home a migration pass has already moved is served from ``state/``; a root copy left
    alongside it does not shadow the one the rest of the tree moved with it."""
    _write_env(home / "state" / ".env", "OPENROUTER_API_KEY=from-state\n")
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    from hermes_cli.config import load_env, save_env_value

    assert load_env()["OPENROUTER_API_KEY"] == "from-state"

    save_env_value("ANTHROPIC_API_KEY", "rotated")
    rotated = (home / "state" / ".env").read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY=rotated" in rotated
    assert "from-root" in (home / ".env").read_text(encoding="utf-8"), "the root copy is not the writer's target"


def test_a_fresh_home_writes_the_identity_marker_spelling(home):
    """Neither copy exists, so resolution lands on the ROOT spelling rather than the destination:
    a first ``hermes setup`` that created ``state/.env`` would leave profile liveness
    (``_PROFILE_IDENTITY_MARKERS``) reading a file that was never written."""
    assert not (home / "state").exists()

    from hermes_cli.config import save_env_value

    assert hermes_constants.get_env_path() == home / ".env"

    save_env_value("OPENROUTER_API_KEY", "fresh")
    assert "OPENROUTER_API_KEY=fresh" in (home / ".env").read_text(encoding="utf-8")
    assert not (home / "state" / ".env").exists()


def test_an_empty_new_copy_does_not_hide_a_populated_root_copy(home):
    """The rung the auth ladder does not need. An empty ``state/.env`` defines no keys, so honouring
    it would blank out a real ``.env`` with nothing — and Hermes writes empty ``.env`` files on
    purpose (``hermes doctor --fix``, a crashed ``profile create``), so "exists" cannot mean
    "authoritative" the way it can for a JSON store."""
    _write_env(home / "state" / ".env", "")
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    from hermes_cli.config import load_env

    assert hermes_constants.get_env_path() == home / ".env"
    assert load_env()["OPENROUTER_API_KEY"] == "from-root"


def test_an_empty_copy_reads_as_no_secrets_wherever_it_sits(home):
    """Both spellings of "empty" have to agree, because the readers behind this resolver all fail
    soft to ``{}``: a ``.env`` that resolves empty contributes no keys AND claims no identity, which
    is what ``named_profile_has_servable_identity`` decides on for the root spelling today."""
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
    """(a) A named home a migration pass already moved resolves the new spelling through the
    per-home twin — the read ``build_profile_secret_scope`` and the other explicit-home sites
    serve from agrees with the ambient answer."""
    home = tmp_path / "named"
    _write_env(home / "state" / ".env", "OPENROUTER_API_KEY=from-state\n")
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    assert hermes_constants.default_env_path_for(home) == home / "state" / ".env"
    assert hermes_constants.default_env_path_for(str(home)) == home / "state" / ".env"


def test_per_home_resolver_falls_back_to_the_root_copy(tmp_path):
    """(b) A named home no migration pass has moved keeps the root spelling it has always used."""
    home = tmp_path / "named"
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    assert hermes_constants.default_env_path_for(home) == home / ".env"


def test_per_home_resolver_empty_state_copy_falls_through(tmp_path):
    """(c) The credential-wipe guard, through the per-home twin: an empty ``state/.env`` defines
    no keys, so honouring it would blank out a real root ``.env`` with nothing."""
    home = tmp_path / "named"
    _write_env(home / "state" / ".env", "")
    _write_env(home / ".env", "OPENROUTER_API_KEY=from-root\n")

    assert hermes_constants.default_env_path_for(home) == home / ".env"


def test_per_home_resolver_fresh_home_resolves_the_root_spelling(tmp_path):
    """(d) A fresh named home (neither copy) resolves the ROOT spelling — identity detection
    reads the root, so a writer following this answer cannot orphan the marker."""
    home = tmp_path / "named"
    home.mkdir()

    assert hermes_constants.default_env_path_for(home) == home / ".env"


def test_per_home_resolver_agrees_with_the_ambient_resolver(home):
    """One ladder, not two: for the ambient home the per-home twin and ``get_env_path()``
    cannot disagree — the twin shares ``_resolve_env_path_for``, it does not re-spell it."""
    _write_env(home / "state" / ".env", "OPENROUTER_API_KEY=from-state\n")

    assert hermes_constants.default_env_path_for(home) == hermes_constants.get_env_path()