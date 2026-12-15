"""The ``.env`` contract at its call sites: readers and writers resolve ``.env`` through the contract.

Each test seeds a populated ``state/.env`` beside a stale root ``.env`` that disagrees.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import hermes_constants
from hermes_cli import config as _config_module  # see note below
from hermes_cli import profiles as profiles_mod
from hermes_cli import send_cmd
from hermes_cli.profile_channels import (
    channel_platforms_configured, shared_channel_credentials, strip_channel_settings,
)
from hermes_cli.relay_plugin_cutover import RELAY_PLUGINS_CONFIG_ENV
from hermes_cli.relay_plugin_migrate import LEGACY_RELAY_EXPORT_ENV_VARS, migrate_profile_relay_env
from hermes_cli.web_server_profiles import _fallback_profile_dicts
from tests.hermes_cli._relocation_helpers import seed_two_spellings

# NOTE: ``hermes_cli.config`` is imported at module scope on purpose: its import graph probes the
# toolchain before the per-test ``home_io_guard`` fixture wraps ``os.stat``.


def _write(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


@pytest.fixture
def ambient_home(tmp_path, monkeypatch):
    """An ambient home with ``HERMES_HOME`` pointing at it."""
    root = tmp_path / "hermes-home"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setattr(hermes_constants, "_default_hermes_root_memo", None)
    return root

# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def test_relay_migration_rewrites_the_migrated_env_in_place(tmp_path):
    """``migrate_profile_relay_env`` reads and writes the profile's ``.env`` in place."""
    pytest.importorskip("nemo_relay")
    home = tmp_path / "profile"
    _write(home / "state" / ".env", "\n".join((
        "OPENAI_API_KEY=sk-test",
        "HERMES_NEMO_RELAY_ATIF_ENABLED=1",
        f"HERMES_NEMO_RELAY_ATIF_OUTPUT_DIRECTORY={home}/telemetry/atif",
        "HERMES_NEMO_RELAY_ATIF_FILENAME_TEMPLATE=trajectory-{session_id}.json",
        "",
    )))

    result = migrate_profile_relay_env(home, validate=False)

    assert result.migrated, (result.skipped_reason, result.validation_error)
    migrated = (home / "state" / ".env").read_text(encoding="utf-8")
    assert "# migrated to relay-plugins.toml: HERMES_NEMO_RELAY_ATIF_ENABLED=1" in migrated
    assert f"{RELAY_PLUGINS_CONFIG_ENV}=" in migrated
    assert "OPENAI_API_KEY=sk-test" in migrated, "non-relay keys survive the rewrite"
    assert not (home / ".env").exists(), "the migration must not leave a stray root copy"


def test_clone_strip_edits_the_migrated_env_and_leaves_the_root_copy_alone(tmp_path):
    """``strip_channel_settings`` (the ``--clone`` strip) writes ``state/.env``, not the root copy."""
    profile = tmp_path / "profiles" / "bot2"
    seed_two_spellings(
        profile, ".env", "state/.env",
        legacy_text="TELEGRAM_BOT_TOKEN=stale-root-copy\n",
        declared_text="OPENAI_API_KEY=sk-model\nTELEGRAM_BOT_TOKEN=111:live\n",
    )

    stripped = strip_channel_settings(profile, include_state=False)

    assert "telegram" in stripped
    migrated = (profile / "state" / ".env").read_text(encoding="utf-8")
    assert "TELEGRAM_BOT_TOKEN" not in migrated
    assert "OPENAI_API_KEY=sk-model" in migrated, "the provider key is not a channel setting"
    assert "stale-root-copy" in (profile / ".env").read_text(encoding="utf-8"), \
        "the root copy is not the writer's target"

# ---------------------------------------------------------------------------
# Per-profile readers
# ---------------------------------------------------------------------------


def test_channel_ownership_reads_the_migrated_env(tmp_path):
    """``channel_platforms_configured`` reads the platform from ``state/.env``, not the stale root."""
    profile = tmp_path / "profiles" / "bot2"
    seed_two_spellings(
        profile, ".env", "state/.env",
        legacy_text="DISCORD_BOT_TOKEN=stale-root-copy\n",
        declared_text="TELEGRAM_BOT_TOKEN=111:live\n",
    )

    assert channel_platforms_configured(profile) == ["telegram"]


def test_shared_credentials_compares_the_migrated_envs(tmp_path):
    """``shared_channel_credentials`` compares the per-profile credentials read from ``state/.env``."""
    source = tmp_path / "profiles" / "default"
    clone = tmp_path / "profiles" / "bot2"
    seed_two_spellings(
        source, ".env", "state/.env",
        legacy_text="TELEGRAM_BOT_TOKEN=111:source-root\n",
        declared_text="TELEGRAM_BOT_TOKEN=111:shared\n",
    )
    seed_two_spellings(
        clone, ".env", "state/.env",
        legacy_text="TELEGRAM_BOT_TOKEN=111:clone-root\n",
        declared_text="TELEGRAM_BOT_TOKEN=111:shared\n",
    )

    assert shared_channel_credentials(clone, source) == ["telegram"]


def test_profile_listing_reports_env_from_the_migrated_home(ambient_home, monkeypatch):
    """Both profile listing surfaces report ``has_env`` from ``state/.env``."""
    monkeypatch.setattr(profiles_mod, "_check_gateway_running", lambda home: False)
    monkeypatch.setattr(profiles_mod, "_served_by_running_multiplexer", lambda name: False)
    monkeypatch.setattr(profiles_mod, "_cached_skill_count", lambda home: 0)

    home = ambient_home / "profiles" / "bot1"
    _write(home / "state" / ".env", "OPENAI_API_KEY=sk-live\n")

    assert profiles_mod._profile_info("bot1", home, is_default=False).has_env is True

    entries = {entry["name"]: entry for entry in _fallback_profile_dicts(profiles_mod)}
    assert entries["bot1"]["has_env"] is True

# ---------------------------------------------------------------------------
# CLI surfaces
# ---------------------------------------------------------------------------


def test_send_loads_the_migrated_env(ambient_home, monkeypatch):
    """``_load_hermes_env`` reads the ambient migrated ``state/.env`` into the environment."""
    seed_two_spellings(
        ambient_home, ".env", "state/.env",
        legacy_text="SEND_ROOT_MARKER=1\n",
        declared_text="SEND_MIGRATED_MARKER=1\n",
    )
    for name in ("SEND_MIGRATED_MARKER", "SEND_ROOT_MARKER", "GATEWAY_MULTIPLEX_PROFILES"):
        monkeypatch.delenv(name, raising=False)

    before = dict(os.environ)
    try:
        send_cmd._load_hermes_env()
        assert os.environ.get("SEND_MIGRATED_MARKER") == "1"
        assert "SEND_ROOT_MARKER" not in os.environ
    finally:
        os.environ.clear()
        os.environ.update(before)

# ---------------------------------------------------------------------------
# The other direction: an un-migrated home keeps the root spelling
# ---------------------------------------------------------------------------


def test_an_unmigrated_profile_is_still_read_from_the_root_spelling(tmp_path):
    """A home with no migration keeps the root ``.env`` spelling."""
    profile = tmp_path / "profiles" / "old"
    _write(profile / ".env", "TELEGRAM_BOT_TOKEN=111:legacy\n")

    assert channel_platforms_configured(profile) == ["telegram"]
    assert "telegram" in strip_channel_settings(profile, include_state=False)


def test_every_relay_environment_variable_is_the_legacy_set_this_migration_owns():
    """The writer test's fixture depends on this legacy relay var being in the set."""
    assert "HERMES_NEMO_RELAY_ATIF_ENABLED" in LEGACY_RELAY_EXPORT_ENV_VARS
