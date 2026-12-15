"""A profile home's cache entries live under ``cache/``; readers and migration follow the contract.

Expectations come from ``hermes_home_layout.PROFILE_ROOT_ENTRIES``, never a literal.
"""

from __future__ import annotations

import importlib

import pytest

import hermes_home_layout as layout
from hermes_cli.layout_migration import (
    RELOCATED_PROFILE_CATEGORIES,
    category_relocations,
    migrate_category_root,
)

CACHE_CATEGORY = "cache"
from hermes_constants import get_hermes_cache_path

from tests.hermes_cli._relocation_helpers import (
    assert_reader_coverage,
    declared,
    make_profile_home,
    seed_populated_legacy,
)


def _declared(name: str) -> str:
    return declared(layout.PROFILE, name, (CACHE_CATEGORY,))


_READERS = {
    "provider_models_cache.json": lambda: importlib.import_module(
        "hermes_cli.models"
    )._provider_models_cache_path(),
    "ollama_cloud_models_cache.json": lambda: importlib.import_module(
        "hermes_cli.models_local"
    )._ollama_cloud_cache_path(),
    "models_dev_cache.json": lambda: importlib.import_module("agent.models_dev")._get_cache_path(),
    "models_dev_cache.etag": lambda: importlib.import_module("agent.models_dev")._get_etag_path(),
    ".skills_prompt_snapshot.json": lambda: importlib.import_module(
        "agent.prompt_builder"
    )._skills_prompt_snapshot_path(),
    "context_length_cache.yaml": lambda: importlib.import_module(
        "agent.model_metadata"
    )._get_context_cache_path(),
    "openrouter_model_metadata.json": lambda: importlib.import_module(
        "agent.model_metadata"
    )._get_model_metadata_cache_path(),
    "endpoint_model_metadata.json": lambda: importlib.import_module(
        "agent.model_metadata"
    )._get_endpoint_metadata_cache_path(),
    "openrouter_curated_catalog.json": lambda: importlib.import_module(
        "hermes_cli.models"
    )._openrouter_catalog_disk_path(),
    "nous_recommended_cache.json": lambda: importlib.import_module(
        "hermes_cli.models"
    )._nous_recommended_disk_path(),
    "reasoning_caps.json": lambda: importlib.import_module(
        "hermes_cli.models_reasoning_caps"
    )._reasoning_caps_disk_path(),
    "model_catalog.json": lambda: importlib.import_module("hermes_cli.model_catalog")._cache_path(),
    # The directory name holds a hyphen, so only the string form imports it.
    "router_catalog.json": lambda: importlib.import_module(
        "plugins.model-providers.router"
    )._disk_path(),
    # Resolves against the AUTH STORE's directory, not the process home.
    "oauth_heal_clean.json": lambda: importlib.import_module(
        "hermes_cli.auth_oauth_grants"
    )._oauth_heal_clean_mark_path(),
    "plugin_toolset_keys.json": lambda: importlib.import_module(
        "hermes_cli.plugins"
    )._plugin_toolset_keys_cache_path(),
    "tool_discovery_cache.json": lambda: importlib.import_module(
        "tools.registry"
    )._discovery_cache_path(),
    # The one reader with no helper: resolved inline in ``SessionSchemaMixin._parse_schema_columns``.
    "schema_columns.json": lambda: get_hermes_cache_path("schema_columns.json"),
}

# These readers build their own filename under the resolved directory; the seam is the directory.
_DIR_READERS = {
    "plugin-update-checks": lambda: importlib.import_module(
        "hermes_cli.plugins_cadence"
    )._marker_path().parent,
    # Returns None until ``moa.save_traces`` is on, which the ``home`` fixture turns on.
    "moa-traces": lambda: importlib.import_module("agent.moa_trace")._traces_enabled_and_dir(),
    # Terminal and browser-use resolve a child directory; the seam is its parent.
    "terminal": lambda: importlib.import_module(
        "tools.environments.local"
    )._default_terminal_temp_dir(),
    "browser-use": lambda: importlib.import_module(
        "tools.browser_lightpanda"
    )._state_dir().parent,
}

_ALL_READERS = {**_READERS, **_DIR_READERS}


@pytest.fixture
def home(tmp_path, monkeypatch):
    return make_profile_home(tmp_path, monkeypatch, config_text="moa:\n  save_traces: true\n")


def test_every_repointed_reader_covers_every_cache_entry():
    """The reader list and the relocation table hold the same names."""
    declared = {entry.relpath for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY)}
    assert_reader_coverage(_ALL_READERS, declared)


@pytest.mark.parametrize("name", sorted(_READERS))
def test_a_file_reader_writes_where_the_contract_says(home, name):
    """The reader resolves to the contract path, matching the public helper."""
    path = _READERS[name]()
    assert path == home / _declared(name)
    assert get_hermes_cache_path(name) == path, "reader and helper disagree about the destination"

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"sentinel": true}', encoding="utf-8")
    assert get_hermes_cache_path(name).read_text(encoding="utf-8") == '{"sentinel": true}'
    assert not (home / name).exists(), "the old location was re-created instead of the declared one"


@pytest.mark.parametrize("name", sorted(_DIR_READERS))
def test_a_directory_reader_resolves_under_the_cache_category(home, name):
    """A directory reader resolves to the contract path, matching the public helper."""
    path = _DIR_READERS[name]()
    assert path == home / _declared(name)
    assert get_hermes_cache_path(name) == path


@pytest.mark.parametrize("name", sorted(_ALL_READERS))
def test_a_cache_file_still_at_the_old_path_is_still_served(home, name):
    """An unmigrated home is still served from its legacy path."""
    legacy = seed_populated_legacy(home, name, as_dir=name in _DIR_READERS)
    assert _ALL_READERS[name]() == legacy
    if name not in _DIR_READERS:
        assert get_hermes_cache_path(name).read_text(encoding="utf-8") == '{"carried": "over"}'


def test_an_empty_legacy_directory_does_not_shadow_the_canonical_path(home):
    """An empty legacy directory does not shadow the canonical path."""
    (home / "plugin-update-checks").mkdir()
    assert _DIR_READERS["plugin-update-checks"]() == home / _declared("plugin-update-checks")


def test_the_migration_moves_a_populated_home_and_is_idempotent(home):
    """The migration moves entries whole and a second run changes nothing."""
    for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY):
        src = home / entry.relpath
        src.parent.mkdir(parents=True, exist_ok=True)
        if entry.merge == "unit":
            src.mkdir()
            (src / "payload.json").write_text(entry.relpath, encoding="utf-8")
        else:
            src.write_text(f"contents of {entry.relpath}", encoding="utf-8")

    first = migrate_category_root(home, category=CACHE_CATEGORY)

    assert not first.conflicts, first.conflicts
    assert first.changed
    for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY):
        target = home / _declared(entry.relpath)
        assert target.exists(), f"{entry.relpath} did not reach {target}"
        assert not (home / entry.relpath).exists(), f"{entry.relpath} was copied, not moved"
    moved = (home / _declared("plugin-update-checks")) / "payload.json"
    assert moved.read_text(encoding="utf-8") == "plugin-update-checks"

    second = migrate_category_root(home, category=CACHE_CATEGORY)
    assert not second.changed
    assert not second.moved and not second.merged and not second.identical


def test_the_migration_leaves_a_populated_legacy_directory_alone(home):
    """A populated legacy directory is kept and named in ``report.kept``."""
    alias, canonical = next(
        (alias, canonical)
        for alias, canonical in layout.LEGACY_ALIASES
        if canonical.split("/", 1)[0] == CACHE_CATEGORY
    )
    legacy = home / alias
    legacy.mkdir()
    (legacy / "screenshot.png").write_bytes(b"")

    report = migrate_category_root(home, category=CACHE_CATEGORY)

    assert legacy.is_dir() and (legacy / "screenshot.png").is_file(), "populated legacy data was deleted"
    assert any(str(legacy) in kept for kept in report.kept), report.kept
    assert canonical in " ".join(report.kept), report.kept


def test_the_migration_removes_an_empty_legacy_directory(home):
    """An empty legacy directory is removed and reported as moved."""
    alias = layout.LEGACY_ALIASES[0][0]
    assert layout.LEGACY_ALIASES[0][1].split("/", 1)[0] == CACHE_CATEGORY, "the first alias left the category"
    legacy = home / alias
    legacy.mkdir()

    report = migrate_category_root(home, category=CACHE_CATEGORY)

    assert not legacy.exists(), "an empty legacy stub must be removed, not left to shadow nothing"
    assert any(str(legacy) in moved for moved in report.moved), report.moved
    assert not report.conflicts, report.conflicts


def test_the_migration_refuses_a_pinned_identity_file(home, monkeypatch):
    """A pinned identity file is refused with ValueError before any move."""
    pinned = layout.identity_files(layout.PROFILE)
    assert "config.yaml" in pinned
    assert "state.db" not in pinned, "state.db relocates now; it must not be the refusal probe"

    monkeypatch.setitem(layout.PROFILE_ROOT_ENTRIES, "config.yaml", f"{CACHE_CATEGORY}/config.yaml")
    with pytest.raises(ValueError, match="config.yaml"):
        category_relocations(layout.PROFILE, CACHE_CATEGORY)
    with pytest.raises(ValueError, match="config.yaml"):
        migrate_category_root(home, category=CACHE_CATEGORY)

    monkeypatch.undo()
    relocations = {entry.relpath for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY)}
    assert not relocations & set(pinned), sorted(relocations & set(pinned))
    for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY):
        assert layout.classify(layout.PROFILE, entry.relpath)[0] == CACHE_CATEGORY


def test_a_home_with_no_cache_entries_at_all_is_left_untouched(home):
    """A home with no cache entries is left untouched and ``cache/`` is not created."""
    before = sorted(p.name for p in home.iterdir())

    report = migrate_category_root(home, category=CACHE_CATEGORY)

    assert not report.changed
    assert not report.conflicts, report.conflicts
    assert sorted(p.name for p in home.iterdir()) == before
    assert not (home / "cache").exists(), "the migration must not scaffold the lazy category"


def test_the_relocation_list_is_derived_from_the_contract_not_written_out(home):
    """The relocation list is derived from the contract, not written out as a literal."""
    from hermes_cli import layout_migration

    for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY):
        assert entry.relpath in layout.root_entries(layout.PROFILE)
        assert layout.classify(layout.PROFILE, entry.relpath)[0] == CACHE_CATEGORY
    for other in layout.category_names(layout.PROFILE):
        if other == CACHE_CATEGORY:
            continue
        assert not any(
            layout.classify(layout.PROFILE, e.relpath)[0] == other for e in category_relocations(layout.PROFILE, CACHE_CATEGORY)
        ), f"the cache pass must not move {other} entries"
    assert CACHE_CATEGORY in layout.category_names(layout.PROFILE)
    assert set(RELOCATED_PROFILE_CATEGORIES) <= set(layout.category_names(layout.PROFILE))
