"""The auth store resolves new-first: ``state/auth.json`` when present, else the root spelling.
Unmigrated homes keep root; fresh homes write root (identity detection reads it); the global data-root store is separate.
Readers outside ``auth.py`` use ``_auth_file_path()`` or ``auth_store_path_for(home)``; both-copies tests use different content per spelling.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hermes_cli import auth
import hermes_cli.main as main_mod
# Collection-time imports: a module imported in a test body is policed by the per-test home-I/O
# guard, which refuses paths outside the worktree (P16).
from tests.hermes_cli._relocation_helpers import seed_two_spellings
from tui_gateway import server as tui_server


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home outside ``Path.home()/.hermes``, which ``_auth_file_path`` refuses under pytest."""
    root = tmp_path / "hermes-home"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    return root


def _write_doc(path: Path, doc: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _provider_store(marker: str) -> dict:
    return {"version": 1, "providers": {"openrouter": {"api_key": marker}}}


def _write_store(path: Path, marker: str) -> Path:
    return _write_doc(path, _provider_store(marker))


def _both_copies(home: Path, root_doc: dict, state_doc: dict) -> tuple[Path, Path]:
    """Write different stores at both spellings; return ``(root_path, state_path)``."""
    return seed_two_spellings(
        home, "auth.json", "state/auth.json",
        legacy_text=json.dumps(root_doc), declared_text=json.dumps(state_doc),
    )


def test_relocated_store_is_resolved_when_it_exists(home):
    """A migrated home is served from ``state/`` even when a root copy exists."""
    _write_store(home / "state" / "auth.json", "new")
    _write_store(home / "auth.json", "legacy")

    assert auth._auth_file_path() == home / "state" / "auth.json"
    assert auth._load_auth_store()["providers"]["openrouter"]["api_key"] == "new"


def test_a_home_that_has_not_migrated_keeps_serving_the_root_store(home):
    """An unmigrated home still serves the root store."""
    _write_store(home / "auth.json", "legacy")

    assert auth._auth_file_path() == home / "auth.json"
    assert auth._load_auth_store()["providers"]["openrouter"]["api_key"] == "legacy"


def test_a_fresh_home_writes_the_identity_marker_spelling(home):
    """A fresh home resolves to the root spelling so identity detection sees a first login."""
    assert not (home / "state").exists()

    path = auth._auth_file_path()
    assert path == home / "auth.json"

    auth._save_auth_store({"providers": {"openrouter": {"api_key": "fresh"}}})
    assert json.loads((home / "auth.json").read_text(encoding="utf-8"))["providers"][
        "openrouter"]["api_key"] == "fresh"


def test_the_reader_hands_the_ladder_to_the_shared_helper(home, monkeypatch):
    """``_auth_file_path`` hands the destination-first ladder and root fallback to the shared helper."""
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
    """The data root's ``auth.json`` keeps its own spelling and is not on the profile ladder."""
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
    """``auth_store_path_for`` resolves an explicit home through the same ladder."""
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
    """The credential-pool reader reads a migrated home's ``state/auth.json``."""
    _write_pool_store(home / "state" / "auth.json", {"photon": [{"key": "p"}]})

    from gateway.platform_activation import _credential_pool_names

    assert _credential_pool_names(home) == {"photon"}


def test_the_destination_copy_wins_over_the_root_copy(home):
    """With both copies present, the reader uses ``state/auth.json``, not the root copy."""
    root_path, state_path = _both_copies(
        home,
        {"version": 1, "credential_pool": {"telegram": [{"key": "root"}]}},
        {"version": 1, "credential_pool": {"photon": [{"key": "new"}]}},
    )

    from gateway.platform_activation import _credential_pool_names

    assert auth.auth_store_path_for(home) == state_path
    assert auth._auth_file_path() == state_path
    assert _credential_pool_names(home) == {"photon"}
    assert root_path != state_path


def test_has_any_provider_configured_reads_the_migrated_store(home, monkeypatch):
    """A migrated home's auth store answers ``_has_any_provider_configured``."""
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


def test_has_any_provider_configured_prefers_the_destination_copy(home, monkeypatch):
    """With both copies present, ``_has_any_provider_configured`` uses the destination copy."""
    _both_copies(
        home,
        {"version": 1, "active_provider": "openrouter",
         "providers": {"openrouter": {"api_key": "root"}}},
        {"version": 1, "active_provider": "openai-codex",
         "providers": {"openai-codex": {"tokens": {"access_token": "a"}}}},
    )

    for var in _provider_env_vars():
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setattr(
        auth, "get_auth_status",
        lambda provider_id=None: {"logged_in": provider_id == "openai-codex"})

    assert main_mod._has_any_provider_configured() is True


def test_photon_auth_json_path_follows_the_ladder(home):
    """The Photon plugin's auth path getter follows the ladder."""
    (home / "state").mkdir()
    _write_store(home / "state" / "auth.json", "new")

    from plugins.platforms.photon.auth import _auth_json_path

    assert _auth_json_path() == home / "state" / "auth.json"


def test_photon_auth_json_path_prefers_the_destination_copy(home):
    """With both copies present, the Photon path getter chooses the destination copy."""
    _both_copies(home, _provider_store("root"), _provider_store("destination"))

    from plugins.platforms.photon.auth import _auth_json_path

    assert _auth_json_path() == home / "state" / "auth.json"


def test_openai_native_codex_probe_reads_the_migrated_store(home):
    """The Codex web-search probe reads credentials from the migrated store."""
    (home / "state").mkdir()
    (home / "state" / "auth.json").write_text(
        json.dumps({"version": 1, "providers": {
            "openai-codex": {"tokens": {"access_token": "a"}}}}),
        encoding="utf-8")

    from plugins.web.openai_native.provider import has_codex_credentials

    assert has_codex_credentials() is True


def test_openai_native_codex_probe_prefers_the_destination_copy(home):
    """With both copies present, the Codex probe reads the destination copy."""
    _both_copies(
        home,
        {"version": 1, "providers": {"openrouter": {"api_key": "root"}}},
        {"version": 1, "providers": {"openai-codex": {"tokens": {"access_token": "a"}}}},
    )

    from plugins.web.openai_native.provider import has_codex_credentials

    assert has_codex_credentials() is True


def test_managed_tool_gateway_auth_json_path_follows_the_ladder(home):
    """The managed-tool gateway path getter follows the ladder."""
    (home / "state").mkdir()
    _write_store(home / "state" / "auth.json", "new")

    from tools.managed_tool_gateway import auth_json_path

    assert auth_json_path() == home / "state" / "auth.json"


def test_managed_tool_gateway_path_prefers_the_destination_copy(home):
    """With both copies present, the managed-tool gateway path getter chooses the destination."""
    _both_copies(home, _provider_store("root"), _provider_store("destination"))

    from tools.managed_tool_gateway import auth_json_path

    assert auth_json_path() == home / "state" / "auth.json"


def test_xai_probe_reads_the_migrated_store(home, monkeypatch):
    """The xAI probe reads credentials from the migrated store."""
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    (home / "state").mkdir()
    (home / "state" / "auth.json").write_text(
        json.dumps({"version": 1, "providers": {
            "xai-oauth": {"tokens": {"access_token": "a"}}}}),
        encoding="utf-8")

    from tools.xai_http import has_xai_credentials

    assert has_xai_credentials() is True


def test_xai_probe_prefers_the_destination_copy(home, monkeypatch):
    """With both copies present, the xAI probe reads the destination copy."""
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    _both_copies(
        home,
        {"version": 1, "providers": {"openrouter": {"api_key": "root"}}},
        {"version": 1, "providers": {"xai-oauth": {"tokens": {"access_token": "a"}}}},
    )

    from tools.xai_http import has_xai_credentials

    assert has_xai_credentials() is True


def test_onboarding_due_stamp_reads_the_migrated_store(home, monkeypatch):
    """The onboarding due stamp includes the migrated auth store's signature."""
    from utils import file_signature

    import tui_gateway.methods_onboarding as onboarding

    (home / "state").mkdir()
    auth_path = _write_store(home / "state" / "auth.json", "new")
    monkeypatch.setattr(onboarding, "_profile_home", lambda profile: home, raising=False)

    stamp = onboarding._due_stamp()

    assert file_signature(auth_path.stat()) in stamp


def test_onboarding_due_stamp_prefers_the_destination_copy(home, monkeypatch):
    """With both copies present, the due stamp includes only the destination copy's signature."""
    from utils import file_signature

    import tui_gateway.methods_onboarding as onboarding

    root_path, state_path = _both_copies(
        home, _provider_store("root-copy"), _provider_store("destination-copy"))
    monkeypatch.setattr(onboarding, "_profile_home", lambda profile: home, raising=False)

    stamp = onboarding._due_stamp()

    assert file_signature(state_path.stat()) in stamp
    assert file_signature(root_path.stat()) not in stamp


def test_profile_mirror_prefers_the_destination_copy(home, tmp_path, monkeypatch):
    """The profile mirror copies auth credentials from the destination store; a fresh profile keeps root."""
    _both_copies(home, _provider_store("root-legacy"), _provider_store("destination"))
    profile = tmp_path / "profiles" / "mirrored"
    profile.mkdir(parents=True)
    monkeypatch.setattr(tui_server, "_mirror_voice_sections", lambda path: False)

    mirrored = tui_server._mirror_launch_credentials(profile, {"mirror_credentials": True})

    assert mirrored["auth"] is True
    dst = auth.auth_store_path_for(profile)
    assert dst == profile / "auth.json"
    assert json.loads(dst.read_text(encoding="utf-8"))["providers"]["openrouter"][
        "api_key"] == "destination"


def test_profile_mirror_strips_channels_from_the_destination_env(home, tmp_path, monkeypatch):
    """A migrated clone's bot tokens land in state/.env; the strip must follow the mirror's ladder."""
    from hermes_constants import default_env_path_for

    seed_two_spellings(
        home, ".env", "state/.env",
        legacy_text="OPENAI_API_KEY=sk-root\nTELEGRAM_BOT_TOKEN=1:root-token\n",
        declared_text="OPENAI_API_KEY=sk-state\nTELEGRAM_BOT_TOKEN=1:state-token\n",
    )
    profile = tmp_path / "profiles" / "mirrored-migrated"
    profile.mkdir(parents=True)
    stale = profile / ".env"
    stale.write_text("TELEGRAM_BOT_TOKEN=1:stale\n", encoding="utf-8")
    destination = profile / "state" / ".env"
    destination.parent.mkdir()
    destination.write_text("# seeded stub\n", encoding="utf-8")
    monkeypatch.setattr(tui_server, "_mirror_voice_sections", lambda path: False)

    mirrored = tui_server._mirror_launch_credentials(profile, {"mirror_credentials": True})

    assert mirrored["env"] is True
    assert default_env_path_for(profile) == destination
    copied = destination.read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=sk-state" in copied
    assert "TELEGRAM_BOT_TOKEN" not in copied
    assert stale.read_text(encoding="utf-8") == "TELEGRAM_BOT_TOKEN=1:stale\n"


def test_cloned_grant_strip_reads_the_destination_copy(tmp_path, monkeypatch):
    """``strip_cloned_single_use_oauth_grants`` reads the profile's destination auth store."""
    from hermes_cli.auth_oauth_grants import strip_cloned_single_use_oauth_grants

    data_root = tmp_path / "data-root"
    profile = data_root / "profiles" / "clone"
    profile.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(profile))
    _write_doc(data_root / "auth.json", {"version": 1, "providers": {}})
    state_copy = _write_doc(
        profile / "state" / "auth.json",
        {"version": 1, "providers": {
            "openai-codex": {"tokens": {"refresh_token": "r", "access_token": "a"}}}})

    stripped = strip_cloned_single_use_oauth_grants(profile)

    assert stripped["providers"] == ["openai-codex"]
    assert "openai-codex" not in json.loads(
        state_copy.read_text(encoding="utf-8"))["providers"]


def _provider_env_vars() -> set[str]:
    from hermes_cli.auth import PROVIDER_REGISTRY

    names = {"OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_TOKEN",
             "OPENAI_BASE_URL"}
    for pconfig in PROVIDER_REGISTRY.values():
        if pconfig.auth_type == "api_key":
            names.update(pconfig.api_key_env_vars)
    return names
