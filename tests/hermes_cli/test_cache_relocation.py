"""A profile home's cache entries live under ``cache/``, and the readers and the
migration both follow the contract that says so.

Three things have to be true at once for this relocation to be safe, and each has its
own failure mode:

* a reader writes where the CONTRACT says, not where a literal in its own module says —
  otherwise the file is in one place and the code looks in the other, which is the window
  this change exists to close;
* a home whose migration has not run keeps being served, so an upgrade strands no cache
  (a 5 MB models.dev catalog and a day's cadence markers are not worth a refetch just
  because a table changed);
* the migration moves what is on disk, converges, and refuses the one class of file whose
  loss is unrecoverable: a pinned identity file.

Every expectation here is built from ``hermes_home_layout.PROFILE_ROOT_ENTRIES``, never
from a literal. A test that spelled the expected path out would keep passing after the
contract changed the destination, which is precisely the drift this file exists to catch.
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

# The category under test. Named HERE rather than imported: the pass is category-parameterised
# now, so there is no per-category constant to import and this test is the one place that says
# "the cache category is the one whose readers this file covers".
CACHE_CATEGORY = "cache"
from hermes_constants import get_hermes_cache_path


def _declared(name: str) -> str:
    """The category-relative home the contract gives *name*."""
    resolved = layout.classify(layout.PROFILE, name)
    assert resolved is not None and resolved[0] == CACHE_CATEGORY, (
        f"{name!r} is not a {CACHE_CATEGORY}-category entry; the expectation below would be vacuous"
    )
    return resolved[1]


# Every reader this change repointed, paired with the production function that resolves
# it. The pair is the contract: if a reader starts resolving its own path again, the
# parametrised body fails because the real function and the table disagree.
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
    # The seven catalogs that moved into ``cache/models/`` and the non-model half of
    # ``cache/``, declared by a later commit that repointed every reader to resolve by NAME.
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
    # ``plugins.model-providers.router`` is not a dotted-importable name (the directory holds
    # a hyphen), but ``import_module`` takes the string form verbatim and the package imports.
    "router_catalog.json": lambda: importlib.import_module(
        "plugins.model-providers.router"
    )._disk_path(),
    # ``oauth_heal_clean.json`` resolves against the AUTH STORE's directory, not the process
    # home — it records a fingerprint of the credential stores, so a mark written beside a
    # different profile's store would vouch for the wrong one.
    "oauth_heal_clean.json": lambda: importlib.import_module(
        "hermes_cli.auth_oauth_grants"
    )._oauth_heal_clean_mark_path(),
    "plugin_toolset_keys.json": lambda: importlib.import_module(
        "hermes_cli.plugins"
    )._plugin_toolset_keys_cache_path(),
    "tool_discovery_cache.json": lambda: importlib.import_module(
        "tools.registry"
    )._discovery_cache_path(),
    # ``schema_columns.json`` is the one reader with no callable that hands back its path: the
    # only resolution site is inline in ``SessionSchemaMixin._parse_schema_columns``, so the
    # reader IS the resolver call it makes.
    "schema_columns.json": lambda: get_hermes_cache_path("schema_columns.json"),
}

# These directory readers build their own filename inside the resolved directory, so
# the seam is the directory rather than a file path.
_DIR_READERS = {
    "plugin-update-checks": lambda: importlib.import_module(
        "hermes_cli.plugins_cadence"
    )._marker_path().parent,
    # NOT here: ``source-checks``. It was a profile ``cache`` row and is a DATA ``cache`` row
    # now (``hermes_home_layout.DATA_ROOT_ENTRIES``) -- the memo is keyed on the install, not on
    # the profile that happened to ask. Its reader is covered on the data side in
    # ``test_logs_backups_and_data_root_relocation.py`` (``_DATA_READERS``).
    # ``_traces_enabled_and_dir`` is the seam rather than the path helper because it is the
    # only production code that decides this directory at all — and it returns None until
    # ``moa.save_traces`` is on, which the home fixture below turns on so the reader is
    # reachable rather than short-circuited.
    "moa-traces": lambda: importlib.import_module("agent.moa_trace")._traces_enabled_and_dir(),
    # ``terminal`` is the pruner's managed temp dir, resolved by name. ``browser-use`` has two
    # production readers and NEITHER returns the entry: both resolve it and join a child onto
    # it, and ``_state_dir`` is the one that can be called here — so the entry is its parent.
    # (``browser_use_cli._workspace_dir`` is the other, and it spells
    # ``<home>/cache/browser-use`` as a join, which is why it is not the seam.)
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
    """A profile home the process actually resolves, with an identity marker on it."""
    root = tmp_path / "profile"
    root.mkdir()
    (root / "config.yaml").write_text("moa:\n  save_traces: true\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(root))
    return root


def test_every_repointed_reader_covers_every_cache_entry():
    """The reader list and the table are the same list.

    A cache entry with no reader in this file is an entry whose data would be moved out
    from under code still looking at the root, and a reader for a name the table dropped is
    a reader whose cache silently stopped being found. Both are the same bug, so they are
    asserted together: neither set may have a member the other lacks.
    """
    declared = {entry.relpath for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY)}
    assert set(_ALL_READERS) == declared, (
        f"uncovered: {sorted(declared - set(_ALL_READERS))}, "
        f"orphaned: {sorted(set(_ALL_READERS) - declared)}"
    )


@pytest.mark.parametrize("name", sorted(_READERS))
def test_a_file_reader_writes_where_the_contract_says(home, name):
    """The reader's own resolution IS the expectation — read back through the same helper
    the reader uses, so a reader that bypassed the helper cannot pass."""
    path = _READERS[name]()
    assert path == home / _declared(name)
    assert get_hermes_cache_path(name) == path, "reader and helper disagree about the destination"

    # A reader that can write must also be able to write without a pre-made parent
    # directory: the category is LAZY, so the first write creates it.
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"sentinel": true}', encoding="utf-8")
    assert get_hermes_cache_path(name).read_text(encoding="utf-8") == '{"sentinel": true}'
    assert not (home / name).exists(), "the old location was re-created instead of the declared one"


@pytest.mark.parametrize("name", sorted(_DIR_READERS))
def test_a_directory_reader_resolves_under_the_cache_category(home, name):
    path = _DIR_READERS[name]()
    assert path == home / _declared(name)
    assert get_hermes_cache_path(name) == path


@pytest.mark.parametrize("name", sorted(_ALL_READERS))
def test_a_cache_file_still_at_the_old_path_is_still_served(home, name):
    """The upgrade case: the home has not been migrated yet.

    The fallback has to answer for FILES as well as directories, and under the same
    emptiness rule ``get_hermes_dir`` already uses — a populated legacy path keeps being
    read, an empty stub never shadows the canonical one. Without this an upgrade that
    lands before the migration strands every cache on the machine.
    """
    legacy = home / name
    legacy.parent.mkdir(parents=True, exist_ok=True)
    if name in _DIR_READERS:
        legacy.mkdir()
        (legacy / "carried-over").write_text("x", encoding="utf-8")
        assert _ALL_READERS[name]() == legacy
    else:
        legacy.write_text('{"carried": "over"}', encoding="utf-8")
        assert _ALL_READERS[name]() == legacy
        assert get_hermes_cache_path(name).read_text(encoding="utf-8") == '{"carried": "over"}'


def test_an_empty_legacy_directory_does_not_shadow_the_canonical_path(home):
    """The #27602 rule, restated for these three: a bare directory is scaffolding, not
    legacy use. Served from it, the canonical path would be ignored because of a stub that
    holds nothing."""
    (home / "plugin-update-checks").mkdir()
    assert _DIR_READERS["plugin-update-checks"]() == home / _declared("plugin-update-checks")


def test_the_migration_moves_a_populated_home_and_is_idempotent(home):
    """A populated old tree lands under the contract's destinations, the sources are
    drained, and a second run changes nothing."""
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
    # A directory's payload travelled whole rather than being flattened.
    moved = (home / _declared("plugin-update-checks")) / "payload.json"
    assert moved.read_text(encoding="utf-8") == "plugin-update-checks"

    second = migrate_category_root(home, category=CACHE_CATEGORY)
    assert not second.changed
    assert not second.moved and not second.merged and not second.identical


def test_the_migration_leaves_a_populated_legacy_directory_alone(home):
    """The rule ``get_hermes_dir``'s emptiness check exists for, in the one place that
    deletes.

    A populated legacy path is data a reader is still being served; removing it is the data
    loss. Naming it in ``kept`` is what tells the operator which path is still live.
    """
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
    """The other half: once nothing scaffolds the legacy names any more, a bare one is
    left over from an install that did, and it is what the emptiness check ignores. This
    is what retires the name."""
    alias = layout.LEGACY_ALIASES[0][0]
    assert layout.LEGACY_ALIASES[0][1].split("/", 1)[0] == CACHE_CATEGORY, "the first alias left the category"
    legacy = home / alias
    legacy.mkdir()

    report = migrate_category_root(home, category=CACHE_CATEGORY)

    assert not legacy.exists(), "an empty legacy stub must be removed, not left to shadow nothing"
    assert any(str(legacy) in moved for moved in report.moved), report.moved
    assert not report.conflicts, report.conflicts


def test_the_migration_refuses_a_pinned_identity_file(home, monkeypatch):
    """The one rule whose breakage is unrecoverable.

    ``config.yaml`` and the rest are what identity detection reads to answer
    "is this a Hermes home" and "is this a live profile". A migration that swept one up
    would make the profile stop being listed, served and resolvable with ``-p`` — and it
    would do it silently, on the first start after the update, with no error anywhere. So
    the guard is a raise, not a filter that quietly skips the row.

    ``state.db`` used to be the probe here; it now RELOCATES to ``state/``, so the probe
    is ``config.yaml``, which is still pinned.
    """
    pinned = layout.identity_files(layout.PROFILE)
    assert "config.yaml" in pinned
    assert "state.db" not in pinned, "state.db relocates now; it must not be the refusal probe"

    # A contract edit that both pins a file and places it is a contradiction the mover
    # refuses outright, before anything on disk is touched.
    monkeypatch.setitem(layout.PROFILE_ROOT_ENTRIES, "config.yaml", f"{CACHE_CATEGORY}/config.yaml")
    with pytest.raises(ValueError, match="config.yaml"):
        category_relocations(layout.PROFILE, CACHE_CATEGORY)
    with pytest.raises(ValueError, match="config.yaml"):
        migrate_category_root(home, category=CACHE_CATEGORY)

    # Restored, the same file is neither relocated nor listed: even a placement row that
    # did not contradict the pin could not reach the mover, because ``classify`` resolves
    # identity ahead of placement.
    monkeypatch.undo()
    relocations = {entry.relpath for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY)}
    assert not relocations & set(pinned), sorted(relocations & set(pinned))
    for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY):
        assert layout.classify(layout.PROFILE, entry.relpath)[0] == CACHE_CATEGORY


def test_a_home_with_no_cache_entries_at_all_is_left_untouched(home):
    """The steady state every later start pays for: one probe per entry, nothing moved,
    nothing created. A migration that materialised the lazy ``cache/`` category on the way
    would teach users to look in an empty place."""
    before = sorted(p.name for p in home.iterdir())

    report = migrate_category_root(home, category=CACHE_CATEGORY)

    assert not report.changed
    assert not report.conflicts, report.conflicts
    assert sorted(p.name for p in home.iterdir()) == before
    assert not (home / "cache").exists(), "the migration must not scaffold the lazy category"


def test_the_relocation_list_is_derived_from_the_contract_not_written_out(home):
    """Guards the guard above: if ``category_relocations`` ever became a literal list, a
    contract row added for a new subsystem would relocate a file no reader had been
    repointed for, and this file's coverage assertion would be checking a list nobody
    maintains against the table that does."""
    from hermes_cli import layout_migration

    for entry in category_relocations(layout.PROFILE, CACHE_CATEGORY):
        assert entry.relpath in layout.root_entries(layout.PROFILE)
        assert layout.classify(layout.PROFILE, entry.relpath)[0] == CACHE_CATEGORY
    # Every profile-side category other than this one is somebody else's commit.
    for other in layout.category_names(layout.PROFILE):
        if other == CACHE_CATEGORY:
            continue
        assert not any(
            layout.classify(layout.PROFILE, e.relpath)[0] == other for e in category_relocations(layout.PROFILE, CACHE_CATEGORY)
        ), f"the cache pass must not move {other} entries"
    assert CACHE_CATEGORY in layout.category_names(layout.PROFILE)
    # One category per commit, and every category the pass runs is one whose readers exist.
    assert set(RELOCATED_PROFILE_CATEGORIES) <= set(layout.category_names(layout.PROFILE))
