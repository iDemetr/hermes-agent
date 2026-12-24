"""Contract invariants for the Hermes home layout tables — relations between tables, not inventory."""

import os
import subprocess
from pathlib import Path

import pytest

import hermes_home_layout as layout
import hermes_home_layout_deep as deep

_SIDES = layout.sides()


def _tables(side):
    """The per-side entry table under test."""
    return layout.root_entries(side)


def _others(side):
    return tuple(other for other in _SIDES if other != side)


def _synthetic(entry):
    """A concrete name of the shape *entry* matches, leading dot included."""
    return f"{'.' if entry.dot_prefixed else ''}{entry.base}{entry.prefix}x{entry.suffix}"


def _skeleton_heads(side):
    """The category heads a skeleton creates — the first segment of each ``a/b`` entry."""
    return {directory.split("/", 1)[0] for directory in layout.skeleton_dirs(side)}


@pytest.mark.parametrize(("name", "ladder"), [
    (".env", "default_env_path_for"),
    ("state.db", "default_db_path_for"),
    ("auth.json", "auth_store_path_for"),
])
def test_store_ladder_names_are_refused_by_the_generic_resolver(tmp_path, name, ladder):
    from hermes_constants import get_hermes_home_path

    with pytest.raises(KeyError, match=ladder):
        get_hermes_home_path(name, category="state", home=tmp_path)


def test_env_has_one_answer_on_a_both_copies_home(tmp_path):
    from hermes_constants import default_env_path_for, get_hermes_home_path

    (tmp_path / ".env").write_text("OPENAI_API_KEY=root\n", encoding="utf-8")
    state_env = tmp_path / "state" / ".env"
    state_env.parent.mkdir()
    state_env.write_text("OPENAI_API_KEY=state\n", encoding="utf-8")

    with pytest.raises(KeyError, match="default_env_path_for"):
        get_hermes_home_path(".env", category="state", home=tmp_path)
    assert default_env_path_for(tmp_path) == state_env


def test_every_entry_target_is_a_declared_category_of_its_own_side():
    """A placement names a category its own side declares, never one exclusive to another side."""
    for side in _SIDES:
        declared = set(layout.category_names(side))
        foreign = set().union(
            *(set(layout.category_names(other)) - declared for other in _others(side))
        ) if _others(side) else set()
        for name, target in _tables(side).items():
            if target == name:
                continue
            head = target.split("/", 1)[0]
            assert head in declared, f"{side} entry {name!r} targets undeclared category {head!r}"
            assert head not in foreign, f"{side} entry {name!r} targets {side}-foreign category {head!r}"


def test_root_entries_and_identity_files_never_overlap():
    """An entry in both tables would be 'must not move' and 'move here' at once."""
    for side in _SIDES:
        overlap = set(_tables(side)) & set(layout.identity_files(side))
        assert not overlap, f"{side} tables overlap on {sorted(overlap)}"


def test_skeleton_only_creates_declared_and_never_a_lazy_category():
    """A skeleton dir must be a declared category, and a lazily created one must stay out of it."""
    for side in _SIDES:
        declared = set(layout.category_names(side))
        heads = _skeleton_heads(side)
        assert heads <= declared, f"{side} skeleton creates undeclared {sorted(heads - declared)}"
        lazy = layout.lazy_categories(side)
        assert lazy <= declared, f"{side} lazy table names undeclared {sorted(lazy - declared)}"
        assert not (lazy & heads), f"{side} scaffolds lazily created {sorted(lazy & heads)}"


def test_every_category_of_a_bootstrapped_root_is_either_scaffolded_up_front_or_created_on_first_write():
    """Skeleton and lazy partition a bootstrapped root, so none falls through both."""
    bootstrapped = [side for side in _SIDES if layout.skeleton_dirs(side) or layout.lazy_categories(side)]
    assert layout.INSTALL not in bootstrapped, (
        "the install root is now in the skeleton or lazy table, so it is bootstrapped and "
        "belongs in the partition this test asserts"
    )
    for side in bootstrapped:
        declared = set(layout.category_names(side))
        unaccounted = declared - _skeleton_heads(side) - layout.lazy_categories(side)
        assert not unaccounted, (
            f"{side} categories in neither the skeleton nor the lazy table, so nothing "
            f"creates them: {sorted(unaccounted)}"
        )


def test_the_install_root_has_no_skeleton_because_no_bootstrap_makes_it():
    """The install root is produced by the installer in one pass, so it has no skeleton and no lazy table."""
    assert layout.skeleton_dirs(layout.INSTALL) == (), "something is scaffolding the install root"
    assert layout.lazy_categories(layout.INSTALL) == frozenset(), "a lazy category implies a first writer in this tree"
    assert layout.category_names(layout.INSTALL), "the install root declares no categories at all"


def test_pets_is_a_declared_category_a_fresh_home_creates_and_deleting_it_would_cost_data():
    """``agent.pet.store`` writes ``get_hermes_home()/"pets"``, so the category is scaffolded and not disposable."""
    purpose = next((c for c in layout.PROFILE_CATEGORIES if c.name == "pets"), None)

    assert purpose is not None, "the pet store's directory is not a declared profile category"
    assert purpose.disposable is False
    assert "pets" in _skeleton_heads(layout.PROFILE), "a hand-authored mascot has nowhere to go at a fresh home"
    assert "pets" not in layout.lazy_categories(layout.PROFILE), "a category cannot be both scaffolded and lazy"


def test_classify_resolves_identity_category_mapped_and_unknown():
    """One resolution order, four outcomes: pinned, category, mapped, undeclared."""
    identity = layout.identity_files(layout.PROFILE)[0]
    category = layout.category_names(layout.PROFILE)[0]
    mapped = next(
        (name for name, target in _tables(layout.PROFILE).items() if target != name),
        None,
    )
    assert mapped is not None, "the profile side declares no relocated entry to classify"
    target = _tables(layout.PROFILE)[mapped]
    head = target.partition("/")[0]

    assert layout.classify(layout.PROFILE, identity) == ("identity", identity)
    assert layout.classify(layout.PROFILE, category) == (category, category)
    assert layout.classify(layout.PROFILE, mapped) == (head, target)
    assert layout.classify(layout.PROFILE, "no-such-root-entry") is None


def test_desktop_plugins_is_declared_on_the_data_side_only_and_is_created_lazily():
    """The app-level desktop plugin root is DATA state, lazily created and not disposable."""
    name = "desktop-plugins"

    assert layout.is_category(layout.DATA, name), (
        f"{name!r} is created on every desktop launch under the data root and must be declared "
        f"there, or the validator reports a correct home as undeclared"
    )
    assert layout.classify(layout.DATA, name) == (name, name)
    assert layout.undeclared_entries(layout.DATA, [name]) == ()

    for side in _others(layout.DATA):
        assert not layout.is_category(side, name), (
            f"{name!r} is also declared on the {side} side, so the same name answers for two roots"
        )
        assert layout.classify(side, name) is None, (
            f"{name!r} must not classify on the {side} side"
        )
        assert layout.undeclared_entries(side, [name]) == (name,), (
            f"{name!r} is declared on the data side only, so it stays an unknown name on {side}"
        )

    assert _tables(layout.DATA).get(name) == name, (
        "every declared data-root category carries an identity row so the validator sees it as a "
        "declared directory rather than an undeclared name"
    )

    assert name in layout.lazy_categories(layout.DATA), (
        "the desktop app's own root resolution is its first writer; a CLI-only install never makes it"
    )
    assert name not in _skeleton_heads(layout.DATA), "a category cannot be both scaffolded and lazy"

    category = next(c for c in layout.DATA_ROOT_CATEGORIES if c.name == name)
    assert category.disposable is False, (
        "installed third-party plugins are not rebuilt by ensureDir -- only the empty root is, so "
        "marking this disposable publishes that deleting it costs nothing"
    )


def test_undeclared_entries_preserves_input_order_without_duplicates():
    """The validator reports offenders in inventory order, once each."""
    declared = layout.category_names(layout.PROFILE) + layout.identity_files(layout.PROFILE)
    undeclared = f"{declared[0]}-undeclared"
    known = declared[0]

    assert layout.undeclared_entries(
        layout.PROFILE, [undeclared, known, undeclared, "another-undeclared", known]
    ) == (undeclared, "another-undeclared")


def test_the_install_side_is_declared_and_classifiable_like_every_other_side():
    """The third root answers every per-side question, and answers them about ITSELF."""
    assert layout.INSTALL in _SIDES
    assert layout.category_names(layout.INSTALL), "the install side declares no categories"

    for category in layout.category_names(layout.INSTALL):
        assert layout.is_category(layout.INSTALL, category)
        assert layout.classify(layout.INSTALL, category) == (category, category), (
            f"{category!r} is a declared install category and must classify as itself, so the "
            f"validator sees a directory rather than an undeclared name"
        )
        assert layout.classify(layout.INSTALL, category) is not None

    categories = set(layout.category_names(layout.INSTALL))
    assert layout.root_entries(layout.INSTALL), "the install side declares no root entries"
    for name, target in layout.root_entries(layout.INSTALL).items():
        resolved = layout.classify(layout.INSTALL, name)
        assert resolved is not None, f"{name!r} is declared and does not classify"
        assert resolved == (target.split("/", 1)[0], target), (
            f"{name!r} is placed at {target!r} but classifies as {resolved!r}"
        )
        assert resolved[0] in categories or target == name, (
            f"{name!r} is a relocation into {resolved[0]!r}, which the install side does not "
            f"declare as a category"
        )
        assert resolved[0] != "identity", f"{name!r} is pinned, so it cannot also carry a placement"
        assert layout.is_marker(layout.INSTALL, name) is False
        assert layout.undeclared_entries(layout.INSTALL, [name]) == ()

    assert deep.subcategories(layout.INSTALL) == ()
    assert deep.subcategory_disagreements(layout.INSTALL) == ()
    assert deep.classify_subcategory(layout.INSTALL, "no-such-entry") is None
    for name in layout.root_entries(layout.INSTALL):
        assert deep.classify_subcategory(layout.INSTALL, name) is None


def test_classify_deep_answers_the_second_level():
    """The one question the second level has to answer, per declaring mechanism (TD-13)."""
    assert deep.classify_deep(layout.PROFILE, "cron/output") == "deep-subtree"
    assert deep.classify_deep(layout.PROFILE, "cron/output/job/1.md") == "deep-subtree"
    assert deep.classify_deep(layout.PROFILE, "cache/banner_snapshot.json") == "deep-file"
    assert deep.classify_deep(layout.PROFILE, "cache/models/models_dev.json") == "subcategory"
    assert deep.classify_deep(layout.PROFILE, "state/state.db") == "entry"
    assert deep.classify_deep(layout.PROFILE, "logs") == "category"
    assert deep.classify_deep(layout.PROFILE, "cache/invented.json") is None
    assert deep.classify_deep(layout.PROFILE, "not-a-category/x") is None
    assert deep.classify_deep(layout.DATA, "profiles/sibling/home") == "deep-subtree"
    assert deep.classify_deep(layout.INSTALL, "bin/hermes-cli") == "deep-subtree"


@pytest.mark.parametrize("path", [
    "cron/inflight_forced_releases.jsonl",
    "cron/usage_audit.jsonl",
    "cron/external-workers",
    "logs/gateway-shutdown-diag.log",
    "gateway/dead_targets.json",
    "gateway/restart_loop.json",
    "gateway/discord_message_recovery.db",
])
def test_new_deep_names_resolve_and_round_trip_in_a_scratch_home(tmp_path, path):
    from hermes_constants import get_hermes_deep_path

    assert deep.is_declared_deep(layout.PROFILE, path)
    resolved = get_hermes_deep_path(path, home=tmp_path)
    assert resolved == tmp_path / path
    resolved.parent.mkdir(parents=True, exist_ok=True)
    if deep.classify_deep(layout.PROFILE, path) == "deep-file":
        resolved.write_text("probe\n", encoding="utf-8")
        assert resolved.read_text(encoding="utf-8") == "probe\n"
    else:
        resolved.mkdir(parents=True, exist_ok=True)
        assert resolved.is_dir()


def test_deep_entries_are_consistent_and_never_contradict_a_root_row():
    for side in layout.sides():
        assert deep.deep_entry_disagreements(side) == (), side
        for entry in deep.deep_entries(side):
            assert entry.purpose, f"{entry.path} must say what it is"
            assert deep.is_declared_deep(side, entry.path), entry.path


def test_the_install_id_lock_is_declared_adjacent_to_the_identity_it_guards():
    """``.install_id.lock`` is adjacent to ``install_id``: its base does not move, and the writer includes the dot."""
    rows = [entry for entry in layout.derived_entries(layout.INSTALL) if entry.base == "install_id"]
    assert len(rows) == 1, (
        f"expected exactly one derived row for install_id on the install side, got {rows!r}"
    )
    (row,) = rows

    assert row.category is None, (
        "a lock guarding the identity file must stay beside it; relocating it makes the "
        "guard report holding while protecting nothing"
    )
    assert layout.root_entries(layout.INSTALL).get(row.base) == row.base, (
        "the row is only safely ADJACENT because its base is declared in place -- a relocated "
        "base would need its companion relocated with it, which this side never does"
    )
    assert row not in layout.derived_entries(layout.PROFILE)
    assert row not in layout.derived_entries(layout.DATA)

    for name in (".install_id.lock", _synthetic(row)):
        assert layout.classify_derived(layout.INSTALL, name) == (None, "install_id"), (
            f"{name!r} does not classify as ADJACENT to install_id"
        )
        assert layout.undeclared_entries(layout.INSTALL, [name]) == (), (
            f"{name!r} is derived from a declared entry, so it is a known name"
        )
    for name in ("install_id.lock", ".install_id-7f3c.tmp", "install_id"):
        assert layout.classify_derived(layout.INSTALL, name) is None, (
            f"{name!r} is not the lock's name and must not be declared as its companion"
        )


def test_a_sidecar_derived_name_is_never_declared_relocatable():
    """A hyphen-appended companion is a SQLite sidecar, and a sidecar cannot move."""
    for side in _SIDES:
        for entry in layout.derived_entries(side):
            if entry.suffix.startswith("-"):
                assert entry.category is None, (
                    f"{side} sidecar of {entry.base!r} is declared relocatable into "
                    f"{entry.category!r}, but it must stay beside its base"
                )


def test_a_derived_name_of_a_relocated_base_is_adjacent_because_it_must_follow_it():
    """A companion of a relocated base follows it, lands in its category, or is an inert ``.bak``."""
    relocated_companions = []
    for side in _SIDES:
        declared = set(layout.root_entries(side)) | set(layout.identity_files(side))
        for entry in layout.derived_entries(side):
            assert entry.base in declared, (
                f"{side} derived name for {entry.base!r}, which is neither a declared "
                f"root entry nor a pinned identity file of this side"
            )
            target = layout.root_entries(side).get(entry.base)
            if target is not None and target != entry.base:
                relocated_companions.append((side, entry))
                if entry.category is None:
                    continue
                if entry.category == target.split("/", 1)[0]:
                    continue
                assert entry.suffix == ".bak", (
                    f"{side} companion {entry.base}{entry.prefix}*{entry.suffix} of "
                    f"{entry.base!r} is declared relocatable into {entry.category!r}, "
                    f"but the contract moves {entry.base!r} to {target!r} and the two "
                    f"must not be separated: only an inert snapshot copy may land elsewhere"
                )
    assert relocated_companions, (
        "no side declares a companion of a relocated base, so the ADJACENT disposition "
        "is unexercised and the partition is untested"
    )


def test_classify_derived_separates_adjacent_from_relocatable_and_rejects_the_rest():
    """One matcher, three outcomes: adjacent, relocatable, not derived at all."""
    adjacent = relocatable = 0
    for side in _SIDES:
        entries = layout.derived_entries(side)
        sidecar = next((entry for entry in entries if entry.category is None), None)
        movable = next((entry for entry in entries if entry.category is not None), None)
        if sidecar is not None:
            assert layout.classify_derived(side, _synthetic(sidecar)) == (None, sidecar.base)
            adjacent += 1
        if movable is not None:
            assert layout.classify_derived(side, _synthetic(movable)) == (movable.category, movable.base)
            relocatable += 1
        assert layout.classify_derived(side, "no-such-derived-name") is None
    assert adjacent, "no side declares an adjacent derived name, so sidecars are unclassified"
    assert relocatable, "no side declares a relocatable derived name, so the category is never exercised"


def test_undeclared_entries_ignores_unmanaged_and_derived_but_reports_the_unknown():
    """Only a name no table accounts for is a violation; unmanaged and derived names are known."""
    side = layout.PROFILE
    unmanaged = layout.UNMANAGED_ENTRIES[side][0]
    derived = _synthetic(layout.derived_entries(side)[0])
    unknown = "an-entry-no-table-accounts-for"

    assert layout.unmanaged_entries(side, [unmanaged, derived, unknown, unmanaged]) == (unmanaged,)
    assert layout.undeclared_entries(side, [unmanaged, derived, unknown, derived]) == (unknown,)


def test_every_derived_category_is_a_declared_category_of_its_own_side():
    """A derived placement names a category its own side declares, or none (ADJACENT)."""
    for side in _SIDES:
        declared = set(layout.category_names(side))
        for entry in layout.derived_entries(side):
            if entry.category is not None:
                assert entry.category in declared, (
                    f"{side} derived name for {entry.base!r} targets undeclared "
                    f"category {entry.category!r}"
                )
def _make_directory_link(link: Path, target: Path) -> str | None:
    """Make *link* a real link to *target*: on Windows a junction via ``mklink /J``. Returns None or a skip reason."""
    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True, text=True, check=False,
        )
        if result.returncode != 0 or not link.exists():
            return f"could not create a junction here: {result.stdout.strip()} {result.stderr.strip()}"
        return None
    link.symlink_to(target, target_is_directory=True)
    return None


@pytest.mark.skipif(os.name != "nt", reason="the Windows arm is the one pathlib cannot see")
def test_a_windows_junction_is_never_a_tree_walk(tmp_path):
    """Removing a profile home must remove the LINK, never the shared tree behind it: ``shutil.rmtree`` follows a Windows junction and ``Path.is_symlink()`` is False for one."""
    from hermes_cli.data_cleanup import DataRemovalPlan, remove_data
    from hermes_home_layout_remove import remove_tree_unless_link

    shared = tmp_path / "shared" / "lsp"
    (shared / "node_modules" / "pyright").mkdir(parents=True)
    (shared / "node_modules" / "pyright" / "index.js").write_text("downloads", encoding="utf-8")
    (shared / "node_modules" / "yaml-language-server").mkdir(parents=True)

    def _profile(name: str) -> Path:
        home = tmp_path / "profiles" / name
        home.mkdir(parents=True)
        (home / "config.yaml").write_text("model: {}\n", encoding="utf-8")
        reason = _make_directory_link(home / "lsp", shared)
        assert reason is None, reason
        return home

    home = _profile("default")
    remove_tree_unless_link(home)
    assert not home.exists()
    assert (shared / "node_modules" / "pyright" / "index.js").read_text(encoding="utf-8") == "downloads"
    assert (shared / "node_modules" / "yaml-language-server").is_dir()

    other = _profile("work")
    removed, failed = remove_data(DataRemovalPlan(home=tmp_path, remove=(other / "lsp",), keep=()))
    assert not failed and removed == [other / "lsp"]
    assert not (other / "lsp").exists(), "the link entry itself must be gone"
    assert (shared / "node_modules" / "pyright" / "index.js").is_file(), (
        "the shared tree is every OTHER profile's assets too; one wipe must not take it"
    )


def test_a_shared_category_link_is_declared_and_the_convention_lands_where_it_says(tmp_path):
    """``lsp`` and ``pets`` MAY be one shared tree; the declaration records where and acts on nothing."""
    from hermes_home_layout_check import check_home

    links = layout.SHARED_CATEGORY_LINKS
    assert set(links) == {"lsp", "pets"}, "the convention is these two categories and no others"
    for category, convention in links.items():
        assert layout.is_category(layout.PROFILE, category), f"{category!r} is not a profile category"
        assert convention == f"shared/{category}", (
            "the convention is one location shape for every shared category: "
            "<data root>/shared/<category>"
        )

    plain = tmp_path / "plain"
    (plain / "pets" / "boba").mkdir(parents=True)
    (plain / "pets" / "boba" / "pet.json").write_text("{}", encoding="utf-8")
    assert check_home(layout.PROFILE, plain).is_failure is False

    linked = tmp_path / "linked"
    linked.mkdir()
    reason = _make_directory_link(linked / "pets", plain / "pets")
    if reason is None:
        assert check_home(layout.PROFILE, linked).is_failure is False, (
            "a category that is a link to a shared tree is still the category the table declares"
        )

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    for directory in layout.skeleton_dirs(layout.PROFILE):
        (fresh / directory).mkdir(parents=True, exist_ok=True)
    assert not any((fresh / category).is_symlink() for category in links), (
        "nothing in the skeleton may create a shared link in an operator's home unasked"
    )
    assert not (set(links) & set(layout.category_names(layout.DATA))), (
        "the convention is per-profile; a category named here must not also be a data-root "
        "category, or the 'shared' location would be ambiguous"
    )


def test_upstream_84a7817_new_entities_are_declared_on_their_sides():
    """§5 entities land where our contract puts credentials/state, caches and platforms."""
    profile_rows = {
        ".op.env": "state/.op.env",
        "proxy_token": "state/proxy_token",
        "browser-profile": "state/browser-profile",
        "chrome-debug": "state/chrome-debug",
        "browser_auth": "state/browser_auth",
        "browser-profiles": "state/browser-profiles",
        "browser_profiles": "state/browser_profiles",
        "webapp": "state/webapp",
        "mcp-tokens": "state/mcp-tokens",
        "downloads": "cache/downloads",
        "a2a_conversations": "platforms/a2a/conversations",
        "plugin-data": "state/plugin-data",
        "skill-bundles": "state/skill-bundles",
        "relay-plugins.toml": "state/relay-plugins.toml",
        "runs_idempotency.db": "state/runs_idempotency.db",
        "webhook_subscriptions.json": "state/webhook_subscriptions.json",
        ".anthropic_oauth.json": "state/.anthropic_oauth.json",
        "auth": "state/auth",
        "bws_cache.json": "cache/bws_cache.json",
        "bws_cache.enc.json": "cache/bws_cache.enc.json",
        "op_cache.json": "cache/op_cache.json",
        "photon-sidecar.json": "runtime/photon-sidecar.json",
        "dashboard-themes": "state/dashboard-themes",
        "dashboard_auth": "state/dashboard_auth",
        "weixin": "platforms/weixin",
        ".copilot_jwt.json": "state/.copilot_jwt.json",
        "teams_pipeline_store.json": "platforms/teams/pipeline_store.json",
        "npmrc": "state/npmrc",
        "proxy": "state/proxy",
        "backend_migration": "state/backend_migration",
        "backend_migration.json": "state/backend_migration.json",
        "gateway-connections.json": "state/gateway-connections.json",
        "gateway-connection-tokens.json": "state/gateway-connection-tokens.json",
        "hermes_state.db": "state/hermes_state.db",
        "desktop-installed-apps.json": "cache/desktop-installed-apps.json",
    }
    entries = layout.root_entries(layout.PROFILE)
    for name, target in profile_rows.items():
        assert entries.get(name) == target, f"{name!r} is placed at {entries.get(name)!r}"
        assert layout.classify(layout.PROFILE, name) == (target.split("/", 1)[0], target)

    assert layout.root_entries(layout.DATA)["cloud_install_accounts.json"] == (
        "shared/cloud_install_accounts.json"
    )
    assert "telemetry" not in layout.root_entries(layout.DATA), (
        "shared_metrics resolves get_hermes_home()/telemetry, a PROFILE path; a DATA row "
        "would claim a spelling no writer uses"
    )
    assert layout.root_entries(layout.INSTALL)["install-stamp.json"] == "install-stamp.json"
    assert layout.root_entries(layout.INSTALL)[".bytecode-fingerprint"] == ".bytecode-fingerprint"
    assert layout.root_entries(layout.INSTALL)[".web_ui_build.lock"] == ".web_ui_build.lock"

    deep_rows = {
        "state/auth/google_oauth.json": "deep-file",
        "state/dashboard-themes": "deep-subtree",
        "state/dashboard_auth/basic-revoked-sessions.json": "deep-file",
        "state/plugin-data": "deep-subtree",
        "state/skill-bundles": "deep-subtree",
    }
    for path, kind in deep_rows.items():
        assert deep.classify_deep(layout.PROFILE, path) == kind, path
    # Their directories are relocated as whole root-entry trees.
    for path in (
        "state/telemetry/shared_metrics",
        "platforms/weixin/accounts",
        "platforms/a2a/conversations",
    ):
        assert deep.classify_deep(layout.PROFILE, path) == "entry", path
    assert deep.classify_deep(layout.DATA, "kanban/.dispatcher.lock") == "deep-file"
    assert deep.classify_deep(layout.DATA, "state/telemetry/shared_metrics") is None


def test_new_entities_derived_companions_are_adjacent_to_their_bases():
    for base in ("runs_idempotency.db", "hermes_state.db"):
        for suffix in ("-wal", "-shm", "-journal"):
            assert layout.classify_derived(layout.PROFILE, f"{base}{suffix}") == (None, base)
    assert layout.classify_derived(layout.PROFILE, ".proxy_token.7f3a.tmp") == (
        None,
        "proxy_token",
    )
    assert layout.classify_derived(layout.PROFILE, "proxy_token") is None
    for base in ("gateway-connections.json", "gateway-connection-tokens.json"):
        assert layout.classify_derived(layout.PROFILE, base) is None, (
            "the store itself is a root entry, not one of its sidecars"
        )
        assert layout.classify_derived(layout.PROFILE, f"{base}.lock") == (None, base)
        assert layout.classify_derived(layout.PROFILE, f"{base}.corrupt-123") == (None, base)


def test_six_legacy_names_have_an_explicit_disposition_and_destination():
    """The §6 names are kept: three exist upstream through _cache_file, three are fork-only."""
    expected = {
        "openrouter_model_metadata.json": "cache/models/openrouter_model_metadata.json",
        "endpoint_model_metadata.json": "cache/models/endpoint_model_metadata.json",
        "tool_discovery_cache.json": "cache/tool_discovery_cache.json",
        "local_endpoint_probes.json": "cache/local_endpoint_probes.json",
        "local-patches.stamp": "state/local-patches.stamp",
        "interrupt_debug.log": "logs/interrupt_debug.log",
    }
    entries = layout.root_entries(layout.PROFILE)
    for name, target in expected.items():
        assert entries.get(name) == target
        assert layout.classify(layout.PROFILE, name) == (target.split("/", 1)[0], target)
        assert layout.undeclared_entries(layout.PROFILE, [name]) == ()
    assert "local-patches.stamp" in layout.identity_files(layout.DATA), (
        "the fork's root_marker_path() keeps the data-root copy; it is pinned there, not relocated"
    )
    assert layout.classify(layout.DATA, "local-patches.stamp") == (
        "identity",
        "local-patches.stamp",
    )
