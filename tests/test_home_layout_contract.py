"""Contract invariants for hermes_home_layout — the Hermes home layout tables.

These assert how the tables relate to EACH OTHER (a placement is declared, an
identity file is never also movable, the skeleton only names declared and
non-lazy categories). They deliberately do not assert the current contents: the
inventory grows with every release, and a test that freezes it would fail on
every routine addition while proving nothing.

The last two are about the two rules that sit around the tables rather than
inside them: a name the operator's own migration owns, which the layout must
neither relocate nor report, and the removal guard that makes a shared
category link safe. Both are here because the file is the root-level test for
the layout engine, and both were worth proving where the tables they justify
are declared.
"""

import os
import subprocess
from pathlib import Path

import pytest

import hermes_home_layout as layout
import hermes_home_layout_deep as deep

_SIDES = layout.sides()


def _tables(side):
    """The per-side entry table under test, so each invariant runs on every side.

    Asked of the module rather than named here: a test that spelled
    ``PROFILE_ROOT_ENTRIES if side == PROFILE else DATA_ROOT_ENTRIES`` would answer the DATA
    table for the install side and keep passing while asserting nothing about it — which is
    how two of these invariants stayed silent about a root that did not exist when they were
    written.
    """
    return layout.root_entries(side)


def _others(side):
    """Every side other than *side* — the pair-wise comparison the cross-side rules need."""
    return tuple(other for other in _SIDES if other != side)


def _synthetic(entry):
    """A concrete name of the shape *entry* matches, with a non-empty varying middle.

    Spelled the way the matcher spells it, leading dot included: a ``dot_prefixed`` row derives
    ``.install_id.lock`` from ``install_id``, so a synthetic name built without the dot would
    match nothing and every derived-name assertion below would quietly be testing the empty
    case.
    """
    return f"{'.' if entry.dot_prefixed else ''}{entry.base}{entry.prefix}x{entry.suffix}"


def _skeleton_heads(side):
    """The category HEADS a skeleton creates — the first segment of each ``a/b`` entry.

    Heads, not the raw entries, because a skeleton entry may be nested below a
    category it is not itself (``logs/curator``): the category table names heads,
    so the partition has to be checked against heads or a nested entry would
    neither match nor be explained.
    """
    return {directory.split("/", 1)[0] for directory in layout.skeleton_dirs(side)}


def test_every_entry_target_is_a_declared_category_of_its_own_side():
    """A placement names a category its own side declares, never one exclusive to another side.

    ``cache``, ``logs`` and ``platforms`` are declared on more than one side on purpose (a
    profile has its own cache, a machine has its own diagnostics), so the cross-side check is
    over the names only the OTHER sides own.

    A ``name -> name`` row is exempt, and that exemption is a finding rather than a loophole:
    on the two home roots every identity row happens to be a declared category, which hid the
    fact that the rule does not apply to one. The install side has plain root FILES among its
    identity rows (``install_id``, the installer, the Electron main process, the installer's
    script cache), and a row that maps a name to itself declares no destination at all -- it
    says "this name is correct where it is", so there is no category for it to name wrongly.
    """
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
    """A skeleton dir must be a declared category, and a lazily created one must stay out of it.

    The two halves are the same contract seen from the skeleton and from the
    lazy table: a category cannot be both scaffolded up front and declared
    created-on-first-write, and a scaffolded directory the category table does
    not know about would be a second source of truth for the layout.
    """
    for side in _SIDES:
        declared = set(layout.category_names(side))
        heads = _skeleton_heads(side)
        assert heads <= declared, f"{side} skeleton creates undeclared {sorted(heads - declared)}"
        lazy = layout.lazy_categories(side)
        assert lazy <= declared, f"{side} lazy table names undeclared {sorted(lazy - declared)}"
        assert not (lazy & heads), f"{side} scaffolds lazily created {sorted(lazy & heads)}"


def test_every_category_of_a_bootstrapped_root_is_either_scaffolded_up_front_or_created_on_first_write():
    """Skeleton and lazy are a PARTITION of a root something BOOTSTRAPS, so none falls through both.

    The two tables together have to account for every declared category OF SUCH A ROOT. A
    category in neither is created by nothing: it is not scaffolded, so it does not exist at a
    fresh home, and no code path ever makes it, so the first write to it either fails or
    silently creates a path the contract never promised. That is how ``skins`` stopped being a
    fresh profile's directory when the skeletons started deriving from this module — the
    category was still declared, just in neither table.

    Compared against category HEADS because a skeleton entry may be nested (``a/b``): the head
    is what the category table names, and the nested tail is placement within a category this
    table does not own.

    Which sides those are is read from the tables rather than written down here, because the
    partition is a claim about WHO CREATES A ROOT and the install root is deliberately outside
    it: nothing bootstraps the install root on a config load, the installer lays it down, and
    every one of its categories has a known first writer that is not a caller of this module.
    A side belongs in this test iff it has a skeleton or a lazy category, and the assertion
    below is that the install root has neither — so the day something DOES start bootstrapping
    it, this test starts holding it to the partition instead of exempting it.
    """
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
    """The decision, asserted as a relationship rather than as a comment nobody can check.

    Two tables and no scaffold: the install root is produced by the installer in one pass, and
    a skeleton entry would be a directory made by nothing -- the exact defect the partition
    test above exists to catch, aimed at the one root where it would be hardest to notice
    because every real install root already has all of these directories on it.

    So the assertions are negative on purpose and they are the WHOLE claim: an empty skeleton,
    an empty lazy table, and a declared category set that is nonetheless non-empty. A test that
    froze the seven category NAMES would fail on every routine addition while proving nothing;
    what must not change is that the root is not bootstrapped.
    """
    assert layout.skeleton_dirs(layout.INSTALL) == (), "something is scaffolding the install root"
    assert layout.lazy_categories(layout.INSTALL) == frozenset(), "a lazy category implies a first writer in this tree"
    assert layout.category_names(layout.INSTALL), "the install root declares no categories at all"


def test_pets_is_a_declared_category_a_fresh_home_creates_and_deleting_it_would_cost_data():
    """``agent.pet.store`` writes ``get_hermes_home()/"pets"``, so the name is a category the
    contract has to know — otherwise a shipped feature's directory reads as a regression on
    every real home.

    The two decisions are the ones a bare inventory row would leave unstated. It is
    SCAFFOLDED for the ``skins`` reason: ``installed_pets`` admits any directory holding a
    usable spritesheet, with no manifest entry and no Hermes write, so a mascot the user
    authored by hand needs the directory to already exist. It is NOT disposable, because
    ``register_local_pet`` writes a locally hatched spritesheet that exists nowhere else —
    ``skills`` is non-disposable for the same reason despite being re-installable from a hub.
    """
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
    """The app-level desktop plugin root is DATA state, and DATA is the only side it names.

    ``apps/desktop/electron/fs-ipc.ts``'s ``desktopPluginsRoot()`` ``ensureDir``s
    ``<data root>/desktop-plugins`` on every launch, so an undeclared name here is not a tidiness
    finding -- it is the validator exiting 1 on a correct home every time the desktop starts.
    What is asserted is the RELATIONSHIP, through the accessors, on three points:

    * it classifies as a category of the DATA side and of no other, so the same string cannot be
      two roots' answer. The profile side's ``plugins`` and the install side's ``hermes-agent``
      are different names for different things, and ``desktop-plugins`` deliberately joins the
      data root because a desktop plugin extends the APP rather than an agent -- which is also
      why ``migrateProfileScopedDesktopPlugins`` renames any profile-scoped copy UP here rather
      than the root spelling being one candidate among several.
    * it is LAZY and not scaffolded. The first writer is the desktop app's own root resolution,
      which a CLI-only install never performs, so scaffolding an empty plugin root in every fresh
      data root would create a directory most homes' one app-visible subsystem makes for itself.
    * it is NOT disposable. ``ensureDir`` rebuilds the empty root, not its contents, so a wipe
      costs the user every installed desktop plugin and leaves behind a plausible empty directory
      that reads as "none installed" rather than as a deletion.
    """
    name = "desktop-plugins"

    assert layout.is_category(layout.DATA, name), (
        f"{name!r} is created on every desktop launch under the data root and must be declared "
        f"there, or the validator reports a correct home as undeclared"
    )
    assert layout.classify(layout.DATA, name) == (name, name)
    assert layout.undeclared_entries(layout.DATA, [name]) == ()

    # Exactly one side. This is the half that would be missed by asserting the data side alone.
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

    # Declared in place: the row is a ``name -> name`` identity row, which is what makes the
    # category exempt from the misplaced bucket by its own name.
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
    """The third root answers every per-side question, and answers them about ITSELF.

    Each accessor used to be the one hardcoding two sides, so the way the install root failed
    was silently: ``category_names`` and ``classify`` keyed off dictionaries the install side
    was simply not in, ``skeleton_dirs`` would have raised ``KeyError``, and the shape of the
    failure differed per accessor. Asserted through the accessors rather than against
    ``_CATEGORIES``/``_SIDE_MEMBERSHIP`` so a table edit and an accessor edit both have to hold
    — the whole point of this side is that a reader reaches it the same way it reaches the
    other two.

    Nothing here names a category or an entry: the inventory grows with every release, and the
    claim is that every declared name round-trips, not which names they are.
    """
    assert layout.INSTALL in _SIDES
    assert layout.category_names(layout.INSTALL), "the install side declares no categories"

    for category in layout.category_names(layout.INSTALL):
        assert layout.is_category(layout.INSTALL, category)
        assert layout.classify(layout.INSTALL, category) == (category, category), (
            f"{category!r} is a declared install category and must classify as itself, so the "
            f"validator sees a directory rather than an undeclared name"
        )
        assert layout.classify(layout.INSTALL, category) is not None

    # Every INSTALL entry round-trips: an identity row resolves to itself and to a category this
    # side declares, so no row can be a relocation into a category nobody owns. The round-trip is
    # through ``classify`` rather than through the dict because ``classify`` is what the validator,
    # the migration and ``hermes_constants`` ask — a table row they never reach proves nothing.
    categories = set(layout.category_names(layout.INSTALL))
    assert layout.root_entries(layout.INSTALL), "the install side declares no root entries"
    for name, target in layout.root_entries(layout.INSTALL).items():
        resolved = layout.classify(layout.INSTALL, name)
        assert resolved is not None, f"{name!r} is declared and does not classify"
        assert resolved == (target.split("/", 1)[0], target), (
            f"{name!r} is placed at {target!r} but classifies as {resolved!r}"
        )
        # A relocation has to name a category this side declares. An identity row does not: it
        # declares no destination, so ``classify`` answers with the name itself, and there is
        # nothing for it to name wrongly.
        assert resolved[0] in categories or target == name, (
            f"{name!r} is a relocation into {resolved[0]!r}, which the install side does not "
            f"declare as a category"
        )
        assert resolved[0] != "identity", f"{name!r} is pinned, so it cannot also carry a placement"
        assert layout.is_marker(layout.INSTALL, name) is False
        assert layout.undeclared_entries(layout.INSTALL, [name]) == ()

    # The two remaining per-side accessors, which have no name to round-trip: they exist so a
    # caller does not have to know this side is outside the scaffolded/lazy partition.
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


def test_deep_entries_are_consistent_and_never_contradict_a_root_row():
    for side in layout.sides():
        assert deep.deep_entry_disagreements(side) == (), side
        for entry in deep.deep_entries(side):
            assert entry.purpose, f"{entry.path} must say what it is"
            assert deep.is_declared_deep(side, entry.path), entry.path


def test_the_install_id_lock_is_declared_adjacent_to_the_identity_it_guards():
    """``.install_id.lock`` is ADJACENT, and ADJACENT because its base does not move.

    ``hermes_cli.install_identity._install_id_file_lock`` opens ``root / ".install_id.lock"``
    with ``O_CREAT`` and holds an OS lock across the read-then-mint window two processes can
    enter together. Both halves of the row are load-bearing and both are asserted here:

    * the disposition is ADJACENT (category ``None``). A lock is advisory, so a holder that
      cannot find the file does not fail — it concludes it has exclusive access and mints. The
      failure of relocating it is not a stale file, it is two identities.
    * the reported owner is ``install_id``, not ``.install_id``. The writer spells the name as a
      literal ``.install_id.lock`` rather than deriving it from the resolved base path, so a row
      that spelled the dot as part of the base would satisfy the matcher and tell every reader
      the lock belongs beside a TEMPORARY FILE PREFIX (``atomic_write_text``'s
      ``tmp_prefix=".install_id-"``). That is why ``DerivedEntry`` carries ``dot_prefixed``
      rather than the base carrying a dot, and this assertion is what keeps the flag honest.

    The concrete name is asserted alongside the synthetic one because the writer has no varying
    segment: ``.install_id.lock`` is a CONSTANT, so a synthetic name is the only one of the two
    that exercises the ``*`` half of the pattern and the real one is the only one that exercises
    what is actually on disk.
    """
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
    # The three shapes that must NOT match: the lock is spelled with a dot and a fixed name, so
    # the base alone, the temporary prefix the atomic writer uses, and the base's own path with
    # a suffix swapped in are three different files.
    for name in ("install_id.lock", ".install_id-7f3c.tmp", "install_id"):
        assert layout.classify_derived(layout.INSTALL, name) is None, (
            f"{name!r} is not the lock's name and must not be declared as its companion"
        )


def test_a_sidecar_derived_name_is_never_declared_relocatable():
    """A hyphen-appended companion is a SQLite sidecar, and a sidecar cannot move.

    SQLite opens ``-wal``/``-shm``/``-journal`` by appending to the EXACT database
    path, so such a name belongs beside its base wherever the base resolves. ``state.db``
    relocates to ``state/`` and its companions travel with it (the migration's
    ``adjacent_companions`` moves base and sidecars as one unit): separating one into
    ``state/`` while the database is elsewhere is not a tidy-up, it is a corrupted
    database.

    The rule keys on the hyphen, not on the base, because a derived name Hermes
    names ITSELF -- a ``.<kind>.lock``, a ``.bak`` snapshot, a ``.bak-<stamp>``
    config copy -- shares a base with a pinned file while carrying no such
    constraint, and those are exactly the ones that may be relocated.
    """
    for side in _SIDES:
        for entry in layout.derived_entries(side):
            if entry.suffix.startswith("-"):
                assert entry.category is None, (
                    f"{side} sidecar of {entry.base!r} is declared relocatable into "
                    f"{entry.category!r}, but it must stay beside its base"
                )


def test_a_derived_name_of_a_relocated_base_is_adjacent_because_it_must_follow_it():
    """The two dispositions partition by what the contract does to the base.

    A base the contract MOVES (``kanban.db`` -> ``kanban/kanban.db``, ``state.db`` ->
    ``state/state.db``) cannot have a companion that lands ANYWHERE ELSE:
    ``kanban_db_connect`` names each lock from the database path, and SQLite resolves each
    sidecar against the exact database path, so the moment the database moves the companion
    has to move with it or the guard silently protects a file nobody opens.

    A base the contract PINS (``config.yaml`` — an identity file) is different, and its
    companions may be filed elsewhere: the base is not going anywhere, so
    ``config.yaml.bak-<stamp>`` can be relocated into ``backups/`` without ever separating
    a companion from its one and only base. The rule is therefore not "no lock is
    relocatable" — that would condemn deliberate rows — but a three-way partition over a
    relocated base's companions: ADJACENT (travelling with it by construction),
    relocatable into the SAME category the base goes to (``state.db.<kind>.lock`` ->
    ``state/``, beside the relocated database; those locks guard work rather than the
    database image, which is why they may move at all), or a ``.bak`` snapshot copy
    (inert bytes restored through the writer's ``{original: backup}`` mapping, never
    resolved from the live base path — the same dispensation the sidecar test below
    grants them). A relocatable lock or sidecar landing anywhere else is the separation
    this test exists to catch.
    """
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
                    continue  # ADJACENT: the migration moves it as one unit with its base
                if entry.category == target.split("/", 1)[0]:
                    continue  # Co-located: lands beside the base it belongs to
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
    """Only a name no table accounts for is a violation.

    The operator's own ``.git`` and a name the filesystem derived from a declared
    entry are both accounted for; reporting either would cry wolf on every real
    home and train the operator to ignore the validator.
    """
    side = layout.PROFILE
    unmanaged = layout.UNMANAGED_ENTRIES[side][0]
    derived = _synthetic(layout.derived_entries(side)[0])
    unknown = "an-entry-no-table-accounts-for"

    assert layout.unmanaged_entries(side, [unmanaged, derived, unknown, unmanaged]) == (unmanaged,)
    assert layout.undeclared_entries(side, [unmanaged, derived, unknown, derived]) == (unknown,)


def test_every_derived_category_is_a_declared_category_of_its_own_side():
    """A derived placement is a placement: it names a category its own side declares.

    The cross-side discipline the root-entry table is held to, applied to the derived
    table as well — and it is a discipline rather than a prohibition, because a derived
    row may name no category at all: ``category is None`` is the ADJACENT disposition,
    which claims a location without claiming a home for the name to move to.
    """
    for side in _SIDES:
        declared = set(layout.category_names(side))
        for entry in layout.derived_entries(side):
            if entry.category is not None:
                assert entry.category in declared, (
                    f"{side} derived name for {entry.base!r} targets undeclared "
                    f"category {entry.category!r}"
                )
def _make_directory_link(link: Path, target: Path) -> str | None:
    """Make *link* a real link to the *target* directory. Returns None, or a skip reason.

    A real one, not a mock, because the whole claim is about how a real filesystem entry
    behaves: on Windows a mount-point REPARSE POINT, created with ``mklink /J`` because that
    needs no privilege (``os.symlink`` on Windows usually does); on POSIX a directory
    symlink. The host-native link is the artefact the code must not recurse into, and a
    ``unittest.mock`` would pass identically whether or not the guard existed.
    """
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
    """Removing a profile home must remove the LINK, never the shared tree behind it.

    The whole hazard, in one behaviour. ``lsp`` and ``pets`` hold only downloaded assets and
    carry no per-profile configuration, so the operator points them at one shared tree per
    machine -- on Windows a junction per profile. Nothing about that is exotic; what is
    catastrophic is that ``shutil.rmtree`` REFUSES a POSIX symlink and FOLLOWS a Windows
    junction. So a profile delete, a data wipe or an uninstall that recursed into one would
    delete the assets for every profile at once, from a routine maintenance command, with no
    error to notice.

    ``Path.is_symlink()`` is the predicate that looks right and is not: it answers False for a
    mount-point reparse point on every Python this tree still supports, which is why the guard
    asks ``pm.filesystem.is_junction`` (the reparse tag) instead. The assertions are on what is
    left on disk -- the shared target's contents, and the link's absence -- because that is the
    property, not the mechanism.

    Two sites, because a helper nothing calls is a helper that protects nothing:
    :func:`hermes_home_layout_remove.remove_tree_unless_link` itself, and
    ``hermes_cli.data_cleanup.remove_data``, which is the data-wipe path and the one place the
    rule used to be written out by hand.
    """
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

    # 1. A profile delete: the home goes, the entry inside it that is a link does not recurse.
    home = _profile("default")
    remove_tree_unless_link(home)
    assert not home.exists()
    assert (shared / "node_modules" / "pyright" / "index.js").read_text(encoding="utf-8") == "downloads"
    assert (shared / "node_modules" / "yaml-language-server").is_dir()

    # 2. The data wipe, through the site that used to carry its own copy of the rule.
    other = _profile("work")
    removed, failed = remove_data(DataRemovalPlan(home=tmp_path, remove=(other / "lsp",), keep=()))
    assert not failed and removed == [other / "lsp"]
    assert not (other / "lsp").exists(), "the link entry itself must be gone"
    assert (shared / "node_modules" / "pyright" / "index.js").is_file(), (
        "the shared tree is every OTHER profile's assets too; one wipe must not take it"
    )


def test_a_shared_category_link_is_declared_and_the_convention_lands_where_it_says(tmp_path):
    """``lsp`` and ``pets`` MAY be one shared tree, and the contract records where — nothing more.

    The convention is the operator's: those two categories hold only downloaded assets, so five
    profiles keeping five copies is five redundant downloads. What is asserted here is the shape
    of the DECLARATION, because "declared, not managed" is a claim that is easy to make and easy
    to erode:

    * it names real categories of a real side, and the convention location is
      ``<data root>/shared/<category>`` — the same path for both, so one rule covers them;
    * declaring one does not make it REQUIRED. A profile with a plain ``pets/`` directory is
      conforming, and the assertions below check a real home holding a real directory and a real
      link side by side to say so;
    * nothing creates a link. The home a fresh profile is built with is built by
      ``hermes_home_layout``'s own tables, and the link table is not one of them — a category
      appearing in it must not be able to make the skeleton write a link into an operator's home,
      which is the invasive move the operator has twice declined.
    """
    from hermes_home_layout_check import check_home

    links = layout.SHARED_CATEGORY_LINKS
    assert set(links) == {"lsp", "pets"}, "the convention is these two categories and no others"
    for category, convention in links.items():
        assert layout.is_category(layout.PROFILE, category), f"{category!r} is not a profile category"
        assert convention == f"shared/{category}", (
            "the convention is one location shape for every shared category: "
            "<data root>/shared/<category>"
        )

    # A home is conforming whether the category is a real directory or a link, and the validator
    # never resolves one to find out.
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

    # And declaring it is not scaffolding it: the tables a fresh home is created from carry no
    # link at all, so no code path can turn the convention into an action.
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


