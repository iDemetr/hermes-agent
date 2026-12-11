"""The ``.env`` contract at its call sites: a reader or writer that owns a home asks
``hermes_constants.default_env_path_for`` / ``get_env_path`` instead of joining ``.env`` onto it.

``PROFILE_ROOT_ENTRIES`` moved ``.env`` to ``state/.env``; the ladder serves a POPULATED
``state/.env`` first and keeps the root spelling for a home nobody has migrated. A call site that
joins ``".env"`` onto a home bypasses that ladder, so on a migrated home it reads the wrong file
(or nothing) and writes a stray one at the root.

Every test here builds the migrated shape on purpose — a populated ``state/.env`` next to a stale
root ``.env`` that DISAGREES — so reverting one site to the root spelling flips the answer and the
test goes red. The un-migrated direction (root spelling still served) is pinned once at the end:
it is the resolver's behaviour, and these sites must not change it.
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

# NOTE: ``hermes_cli.config`` is imported at MODULE scope on purpose. Its import graph probes the
# toolchain with subprocesses (``ver``, ``git``) before the per-test ``home_io_guard`` fixture wraps
# ``os.stat``; importing it lazily inside a test makes that probe read the real install's portable
# CPython runtime, which this checkout's guard refuses (``.hermes-runtime`` vs the resolved
# interpreter prefix — an environment quirk, not product behaviour). Warming it at collection keeps
# the tests about the resolver, not about subprocess locale files.


def _write(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


@pytest.fixture
def ambient_home(tmp_path, monkeypatch):
    """A migrated ambient home: HERMES_HOME points at it, nothing else moved."""
    root = tmp_path / "hermes-home"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setattr(hermes_constants, "_default_hermes_root_memo", None)
    return root


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def test_relay_migration_rewrites_the_migrated_env_in_place(tmp_path):
    """``migrate_profile_relay_env`` reads AND writes the profile's ``.env`` (it comments the legacy
    exporter lines out and appends the toml pointer). Pointed at the root spelling it finds no file
    at all on a migrated profile, so the migration silently reports "no .env" and every legacy
    variable keeps driving Relay from a file the gateway no longer reads."""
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
    """``strip_channel_settings`` (the ``--clone`` credential strip) is a WRITER: it mutates the
    cloned profile's env in place. Aimed at the root spelling it edits the stale copy and leaves the
    live ``state/.env`` bot token intact — the duplicate-bot collision the strip exists to prevent."""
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
    """``channel_platforms_configured`` answers "which bots does this profile own". On a migrated
    profile the answer lives in ``state/.env``; reading the root copy instead reports the stale
    platform (``discord``) and misses the live one (``telegram``)."""
    profile = tmp_path / "profiles" / "bot2"
    seed_two_spellings(
        profile, ".env", "state/.env",
        legacy_text="DISCORD_BOT_TOKEN=stale-root-copy\n",
        declared_text="TELEGRAM_BOT_TOKEN=111:live\n",
    )

    assert channel_platforms_configured(profile) == ["telegram"]


def test_shared_credentials_compares_the_migrated_envs(tmp_path):
    """``shared_channel_credentials`` compares two profiles' CONNECTING credentials. Both sides of
    the comparison are per-profile reads: comparing the root copies while the bots talk through
    ``state/.env`` reports "no shared bot" for exactly the pair that shares one."""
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
    """Both listing surfaces carry ``has_env``: ``hermes profile list`` (``profiles._profile_info``)
    and the dashboard's fallback (``web_server_profiles._fallback_profile_dicts``). A migrated
    profile whose secrets are all in ``state/.env`` must not read as "not configured"."""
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
    """``hermes send`` reuses the gateway's credentials: ``_load_hermes_env`` reads the ambient
    ``.env`` into the process environment. Joined to the root spelling it loaded nothing on a
    migrated home, so `hermes send` refused a platform that IS configured.

    The subparser help string (the same site's second half) is pinned by
    ``tests/hermes_cli/test_send_cmd.py::test_help_and_empty_list_hint_name_the_resolved_home``;
    ``argparse`` construction cannot run here because the home guard refuses the portable CPython
    locale catalog this checkout's interpreter resolves into."""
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
    """The sites above must not have "fixed" the fallback away: a home no migration pass has
    reached has only the root copy, and that is still the file these readers serve."""
    profile = tmp_path / "profiles" / "old"
    _write(profile / ".env", "TELEGRAM_BOT_TOKEN=111:legacy\n")

    assert channel_platforms_configured(profile) == ["telegram"]
    assert "telegram" in strip_channel_settings(profile, include_state=False)


def test_every_relay_environment_variable_is_the_legacy_set_this_migration_owns():
    """Guard on the writer test's fixture: if the legacy var set shrinks, the assertions above
    would pass against a file the migration no longer touches."""
    assert "HERMES_NEMO_RELAY_ATIF_ENABLED" in LEGACY_RELAY_EXPORT_ENV_VARS
