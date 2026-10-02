"""Contract invariants for hermes_home_layout — the Hermes home layout tables.

These assert how the tables relate to EACH OTHER (a placement is declared, an
identity file is never also movable, the skeleton only names declared and
non-lazy categories). They deliberately do not assert the current contents: the
inventory grows with every release, and a test that freezes it would fail on
every routine addition while proving nothing.
"""

import hermes_home_layout as layout

_SIDES = (layout.PROFILE, layout.DATA)


def _tables(side):
    """The per-side entry table under test, so each invariant runs on both sides."""
    return layout.PROFILE_ROOT_ENTRIES if side == layout.PROFILE else layout.DATA_ROOT_ENTRIES


def _other(side):
    return layout.DATA if side == layout.PROFILE else layout.PROFILE


def _synthetic(entry):
    """A concrete name of the shape *entry* matches, with a non-empty varying middle."""
    return f"{entry.base}{entry.prefix}x{entry.suffix}"


def _skeleton_heads(side):
    """The category HEADS a skeleton creates — the first segment of each ``a/b`` entry.

    Heads, not the raw entries, because a skeleton entry may be nested below a
    category it is not itself (``logs/curator``): the category table names heads,
    so the partition has to be checked against heads or a nested entry would
    neither match nor be explained.
    """
    return {directory.split("/", 1)[0] for directory in layout.skeleton_dirs(side)}


def test_every_entry_target_is_a_declared_category_of_its_own_side():
    """A placement names a category its own side declares, never one exclusive to the other side.

    ``cache``, ``state`` and ``platforms`` are declared on BOTH sides on purpose
    (a profile has its own cache and its own platform state), so the cross-side
    check is over the names only the other side owns.
    """
    for side in _SIDES:
        declared = set(layout.category_names(side))
        foreign = set(layout.category_names(_other(side))) - declared
        for name, target in _tables(side).items():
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


def test_every_category_is_either_scaffolded_up_front_or_created_on_first_write():
    """Skeleton and lazy are a PARTITION of the categories, so none falls through both.

    The two tables together have to account for every declared category. A
    category in neither is created by nothing: it is not scaffolded, so it does
    not exist at a fresh home, and no code path ever makes it, so the first write
    to it either fails or silently creates a path the contract never promised.
    That is how ``skins`` stopped being a fresh profile's directory when the
    skeletons started deriving from this module — the category was still declared,
    just in neither table.

    Compared against category HEADS because a skeleton entry may be nested
    (``a/b``): the head is what the category table names, and the nested tail is
    placement within a category this table does not own.
    """
    for side in _SIDES:
        declared = set(layout.category_names(side))
        unaccounted = declared - _skeleton_heads(side) - layout.lazy_categories(side)
        assert not unaccounted, (
            f"{side} categories in neither the skeleton nor the lazy table, so nothing "
            f"creates them: {sorted(unaccounted)}"
        )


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


def test_undeclared_entries_preserves_input_order_without_duplicates():
    """The validator reports offenders in inventory order, once each."""
    declared = layout.category_names(layout.PROFILE) + layout.identity_files(layout.PROFILE)
    undeclared = f"{declared[0]}-undeclared"
    known = declared[0]

    assert layout.undeclared_entries(
        layout.PROFILE, [undeclared, known, undeclared, "another-undeclared", known]
    ) == (undeclared, "another-undeclared")


def test_a_sidecar_derived_name_is_never_declared_relocatable():
    """A hyphen-appended companion is a SQLite sidecar, and a sidecar cannot move.

    SQLite opens ``-wal``/``-shm``/``-journal`` by appending to the EXACT database
    path, so such a name belongs beside its base forever. ``state.db`` is frozen
    at the home root by identity detection, which is what freezes its companions
    with it: relocating one into ``state/`` is not a tidy-up, it is a corrupted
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

    A base the contract MOVES (``kanban.db`` -> ``kanban/kanban.db``) cannot have a
    relocatable companion: ``kanban_db_connect`` names each lock from the database
    path, so the moment the database is moved the lock has to move with it or the
    guard silently protects a file nobody opens.

    A base the contract PINS (``state.db``, ``config.yaml`` — identity files) is
    different, and its companions may be filed elsewhere: the database is not going
    anywhere, so ``state.db.<kind>.lock`` can be relocated into ``state/`` without
    ever separating a lock from its one and only database. The rule is therefore not
    "no lock is relocatable" — that would condemn a deliberate row — but "a lock whose
    base the contract relocates is never itself relocatable".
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
                assert entry.category is None, (
                    f"{side} companion {entry.base}{entry.prefix}*{entry.suffix} of "
                    f"{entry.base!r} is declared relocatable into {entry.category!r}, "
                    f"but the contract moves {entry.base!r} to {target!r} and the two "
                    f"must not be separated"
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


def test_the_root_migration_marker_is_ours_and_the_layout_does_not_manage_it(tmp_path):
    """``.migrated-from-root.json`` is neither relocated nor reported, and its reader still answers.

    Three claims, one test, because they are one decision seen from the three places it could
    come apart. The operator's ruling is that the marker is Hermes's OWN artefact and the layout
    does not manage it, and each half of that is falsifiable separately:

    * NOT relocated — no ``PROFILE_ROOT_ENTRIES`` row, so ``category_relocations`` cannot offer it
      and the migration has nothing to move. A row here is what made
      ``hermes_constants._root_is_migrated`` go through ``get_hermes_home_path``, which raises
      ``KeyError`` the moment the row is gone: a boot-path read coupled to a table edit, where
      the failure is a machine that cannot start.
    * NOT reported — it is on the PROFILE side of ``UNMANAGED_ENTRIES``, so a real home carrying
      one gets the informational ``unmanaged`` bucket and never a ``misplaced`` or ``undeclared``
      verdict. Ours, present, deliberately outside the contract.
    * STILL ANSWERS — ``_root_is_migrated`` reads the profile root directly, so a home whose only
      copy is there is detected. Removing the row must not have quietly turned a migrated root
      back into a monolith, which is the one regression this cleanup could cause.

    The reader is called with an explicit root rather than through ``get_hermes_home()`` because
    the claim is about the FUNCTION, and ``get_hermes_home`` would answer for the process env
    instead of the tree under test.
    """
    from hermes_constants import _root_is_migrated
    from hermes_home_layout_check import check_home

    marker = ".migrated-from-root.json"
    side = layout.PROFILE

    # 1. No placement row: nothing relocates it, and the resolver's KeyError guard is now the
    #    reason the reader below does not ask the contract.
    assert marker not in _tables(side)
    assert layout.classify(side, marker) is None
    assert not layout.is_category(side, marker)

    # 2. Unmanaged, so the validator reports it and does not fail on it.
    assert marker in layout.UNMANAGED_ENTRIES[side]
    assert layout.unmanaged_entries(side, [marker]) == (marker,)
    assert layout.undeclared_entries(side, [marker]) == ()

    home = tmp_path / "profiles" / "default"
    home.mkdir(parents=True)
    (home / marker).write_text("{}", encoding="utf-8")
    report = check_home(side, home)
    assert (report.misplaced, report.undeclared) == ((), ())
    assert marker in report.unmanaged

    # 3. The reader still answers True from the profile root, and answers without raising on a
    #    tree that has no marker at all — the boot path must not depend on the contract.
    root = tmp_path
    assert _root_is_migrated(root) is True
    assert _root_is_migrated(tmp_path / "not-migrated") is False

