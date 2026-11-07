"""The auth store resolves new-first: ``state/auth.json`` when it is there, the root spelling
when it is not.

``auth.json`` relocates to ``state/`` per its ``PROFILE_ROOT_ENTRIES`` row; readers use the new->legacy ladder, root served until migration moves it. The reader
carries a transitional ladder instead, and these tests pin the three states a home can be in
while that is true:

* migrated (the ``state/`` copy exists) — read and written there;
* not migrated (only the root copy) — unchanged behaviour, which is the whole point of a
  fallback;
* fresh (neither copy) — the ROOT spelling, because a first login must produce the file identity
  detection looks for. Defaulting the other way would write a credential store no other reader
  can find.

``_global_auth_file_path()`` is asserted unchanged alongside: the data root's ``auth.json`` is a
different contract row (machine-wide store, its own ADJACENT ``auth.lock``), and this ladder does
not reach it.

The second half pins the READERS outside ``auth.py``: each one joins a home root by hand today, so
it keeps reading the pre-migration copy after a migration moved the store. They resolve through
``_auth_file_path()`` (ambient home) or ``auth_store_path_for(home)`` (explicit home) instead —
never through the generic ``get_hermes_home_path`` resolver, whose both-copies rule is the opposite
one and would split these readers from the auth writer.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import hermes_cli.auth as auth
import hermes_cli.main as main_mod


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home outside ``Path.home()/.hermes``, which is what ``_auth_file_path``'s seat belt
    refuses to touch under pytest."""
    root = tmp_path / "hermes-home"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    return root


def _write_store(path: Path, marker: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "providers": {"openrouter": {"api_key": marker}}}),
                    encoding="utf-8")
    return path


def test_relocated_store_is_resolved_when_it_exists(home):
    """The new spelling wins: a home a migration pass has already moved is served from ``state/``,
    and a store left at the root alongside it does not shadow the one the rest of the tree moved
    with it."""
    _write_store(home / "state" / "auth.json", "new")
    _write_store(home / "auth.json", "legacy")

    assert auth._auth_file_path() == home / "state" / "auth.json"
    assert auth._load_auth_store()["providers"]["openrouter"]["api_key"] == "new"


def test_a_home_that_has_not_migrated_keeps_serving_the_root_store(home):
    """The upgrade case. Falling back to the root spelling is what stops this ladder from
    logging every pre-migration user out."""
    _write_store(home / "auth.json", "legacy")

    assert auth._auth_file_path() == home / "auth.json"
    assert auth._load_auth_store()["providers"]["openrouter"]["api_key"] == "legacy"


def test_a_fresh_home_writes_the_identity_marker_spelling(home):
    """Neither copy exists, so the resolution must land on the ROOT spelling rather than on the
    destination: a first login that creates ``state/auth.json`` leaves profile liveness
    (``_PROFILE_IDENTITY_MARKERS``) and the ADJACENT ``auth.lock`` derivation looking at a file
    that was never written."""
    assert not (home / "state").exists()

    path = auth._auth_file_path()
    assert path == home / "auth.json"

    auth._save_auth_store({"providers": {"openrouter": {"api_key": "fresh"}}})
    assert json.loads((home / "auth.json").read_text(encoding="utf-8"))["providers"][
        "openrouter"]["api_key"] == "fresh"


def test_the_reader_hands_the_ladder_to_the_shared_helper(home, monkeypatch):
    """The ladder is data, not a second walk: ``_auth_file_path`` must hand the destination-first
    candidate order and the root fallback to ``hermes_constants.first_existing_home_entry``.

    Pinning the call (not the helper's internals) is what keeps this the only walk of the two
    spellings: a re-ordered constant or a dropped ``fallback`` shows up here as an argument change.
    """
    import hermes_constants

    seen = {}

    def recorder(candidates, *, accept=None, fallback):
        seen["candidates"] = list(candidates)
        seen["accept"] = accept
        seen["fallback"] = fallback
        return hermes_constants.first_existing_home_entry(
            candidates, accept=accept, fallback=fallback)

    monkeypatch.setattr(auth, "first_existing_home_entry", recorder)
    _write_store(home / "state" / "auth.json", "new")

    assert auth._auth_file_path() == home / "state" / "auth.json"
    assert seen["candidates"] == [home / "state" / "auth.json", home / "auth.json"]
    assert seen["fallback"] == home / "auth.json"
    assert seen["accept"] is Path.exists


def test_the_global_root_store_is_not_part_of_the_ladder(tmp_path, monkeypatch):
    """The data root's ``auth.json`` is its own contract row and keeps its own spelling: a
    profile-mode read-only fallback must not follow a relocation meant for the profile side, or a
    profile that has moved would start borrowing the machine-wide store."""
    data_root = tmp_path / "data-root"
    profile = data_root / "profiles" / "coder"
    profile.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(profile))
    _write_store(data_root / "auth.json", "global")
    _write_store(profile / "state" / "auth.json", "profile-side")

    assert auth._global_auth_file_path() == data_root / "auth.json"
    assert auth._auth_file_path() == profile / "state" / "auth.json"
    assert auth._load_global_auth_store()["providers"]["openrouter"]["api_key"] == "global"
    assert auth._load_auth_store()["providers"]["openrouter"]["api_key"] == "profile-side"


# ── the explicit-home accessor ────────────────────────────────────────────────────────────────


def test_the_accessor_resolves_an_explicit_home_through_the_same_ladder(tmp_path):
    """``auth_store_path_for`` is the named-profile/caller-scoped twin of ``_auth_file_path``:
    migrated -> ``state/``, unmigrated -> root, fresh -> the root spelling a write must create."""
    migrated = tmp_path / "migrated"
    (migrated / "state").mkdir(parents=True)
    (migrated / "state" / "auth.json").write_text("{}", encoding="utf-8")
    assert auth.auth_store_path_for(migrated) == migrated / "state" / "auth.json"

    unmigrated = tmp_path / "unmigrated"
    unmigrated.mkdir()
    (unmigrated / "auth.json").write_text("{}", encoding="utf-8")
    assert auth.auth_store_path_for(unmigrated) == unmigrated / "auth.json"

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert auth.auth_store_path_for(fresh) == fresh / "auth.json"


# ── readers outside auth.py ───────────────────────────────────────────────────────────────────


def _write_pool_store(path: Path, pool: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "credential_pool": pool}), encoding="utf-8")
    return path


def test_platform_activation_reads_the_migrated_store(home):
    """``gateway.platform_activation`` scans the profile's credential pool for activation
    evidence: on a migrated home the pool is in ``state/``, and the root spelling is absent."""
    _write_pool_store(home / "state" / "auth.json", {"photon": [{"key": "p"}]})

    from gateway.platform_activation import _credential_pool_names

    assert _credential_pool_names(home) == {"photon"}


def test_the_destination_copy_wins_over_the_root_copy(home):
    """Both copies present: the ladder is destination-first, the OPPOSITE of the generic
    ``get_hermes_home_path`` rule (a populated root copy wins there) — the split that would put
    these readers on the pre-migration store while the writer moved on."""
    _write_pool_store(home / "auth.json", {"telegram": [{"key": "root"}]})
    _write_pool_store(home / "state" / "auth.json", {"photon": [{"key": "new"}]})

    from gateway.platform_activation import _credential_pool_names

    assert auth.auth_store_path_for(home) == home / "state" / "auth.json"
    assert auth._auth_file_path() == home / "state" / "auth.json"
    assert _credential_pool_names(home) == {"photon"}


def test_has_any_provider_configured_reads_the_migrated_store(home, monkeypatch):
    """``hermes_cli.main`` gates the setup wizard on the auth store: a migrated home must answer
    from ``state/auth.json`` or a logged-in user is sent back to setup.

    ``hermes_cli.main`` is imported at module scope on purpose: its import probes the CHECKOUT's
    ``.git`` (interrupted-pull marker), which lives under this worktree's real home and the
    per-test home-I/O guard refuses — the probe is not auth state.
    """
    (home / "state").mkdir()
    (home / "state" / "auth.json").write_text(
        json.dumps({"version": 1, "active_provider": "openai-codex",
                    "providers": {"openai-codex": {"tokens": {"access_token": "a"}}}}),
        encoding="utf-8")

    for var in _provider_env_vars():
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setattr(
        auth, "get_auth_status",
        lambda provider_id=None: {"logged_in": provider_id == "openai-codex"})

    assert main_mod._has_any_provider_configured() is True


def test_photon_auth_json_path_follows_the_ladder(home):
    """The Photon plugin shares the auth store: its path getter must land where the writer does."""
    (home / "state").mkdir()
    _write_store(home / "state" / "auth.json", "new")

    from plugins.platforms.photon.auth import _auth_json_path

    assert _auth_json_path() == home / "state" / "auth.json"


def test_openai_native_codex_probe_reads_the_migrated_store(home):
    """The web-search availability probe reads the Codex tokens out of the auth store."""
    (home / "state").mkdir()
    (home / "state" / "auth.json").write_text(
        json.dumps({"version": 1, "providers": {
            "openai-codex": {"tokens": {"access_token": "a"}}}}),
        encoding="utf-8")

    from plugins.web.openai_native.provider import has_codex_credentials

    assert has_codex_credentials() is True


def test_managed_tool_gateway_auth_json_path_follows_the_ladder(home):
    """The managed-tool gateway's path getter resolves the profile's own store through the ladder;
    the ``share_auth`` root identity is a READ fallback in ``_read_nous_provider_state``."""
    (home / "state").mkdir()
    _write_store(home / "state" / "auth.json", "new")

    from tools.managed_tool_gateway import auth_json_path

    assert auth_json_path() == home / "state" / "auth.json"


def test_xai_probe_reads_the_migrated_store(home, monkeypatch):
    """``tools.xai_http``'s availability probe reads the xAI tokens out of the auth store."""
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    (home / "state").mkdir()
    (home / "state" / "auth.json").write_text(
        json.dumps({"version": 1, "providers": {
            "xai-oauth": {"tokens": {"access_token": "a"}}}}),
        encoding="utf-8")

    from tools.xai_http import has_xai_credentials

    assert has_xai_credentials() is True


def test_onboarding_due_stamp_reads_the_migrated_store(home, monkeypatch):
    """``tui_gateway`` stamps the files the onboarding answer reads; the auth entry must be the
    migrated spelling, or a first-chat change in ``state/auth.json`` goes unnoticed."""
    from utils import file_signature

    import tui_gateway.methods_onboarding as onboarding

    (home / "state").mkdir()
    auth_path = _write_store(home / "state" / "auth.json", "new")
    # ``_profile_home`` is a server.py global bound onto the module at install time; the reader
    # under test only needs to be told which home it is stamping.
    monkeypatch.setattr(onboarding, "_profile_home", lambda profile: home, raising=False)

    stamp = onboarding._due_stamp()

    assert file_signature(auth_path.stat()) in stamp


def _provider_env_vars() -> set[str]:
    from hermes_cli.auth import PROVIDER_REGISTRY

    names = {"OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_TOKEN",
             "OPENAI_BASE_URL"}
    for pconfig in PROVIDER_REGISTRY.values():
        if pconfig.auth_type == "api_key":
            names.update(pconfig.api_key_env_vars)
    return names
