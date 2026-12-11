"""Behaviour of hermes_home_layout_check — the home-root validator.

Every home here is a temp directory the test builds itself, never a real one: the
validator's whole job is walking a home root, and tests/home_io_guard.py refuses I/O
against the live tree precisely so that code cannot be exercised against one by
accident. Assertions are made against the contract's own tables (a name taken from
``root_entries``, an alias from ``LEGACY_ALIASES``) rather than against literals, so
they describe a RELATIONSHIP between the tables and the report and keep holding as
the inventory grows.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

import hermes_home_layout as layout
import hermes_home_layout_check as checker
import hermes_home_layout_deep as deep
from hermes_home_layout_safety import CONFLICT_JOURNAL_NAME

_SIDES = layout.sides()


def _contract_home(tmp_path: Path, side: str, *, skip: frozenset[str] = frozenset()) -> Path:
    """A home holding exactly what the contract declares: every category as a directory, every pinned file as a file."""
    home = tmp_path / f"{side}-home"
    home.mkdir()
    for name in layout.category_names(side):
        if name not in skip:
            (home / name).mkdir()
    for name in layout.identity_files(side):
        (home / name).write_text("", encoding="utf-8")
    return home


def _derived_name(entry) -> str:
    """A concrete name *entry* derives, spelled the way the matcher spells it.

    The leading dot included, because a ``dot_prefixed`` row's real name has one and a synthetic
    name without it would match nothing — which turns an assertion about the disposition into an
    assertion about the absence of a name.
    """
    return f"{'.' if entry.dot_prefixed else ''}{entry.base}{entry.prefix}x{entry.suffix}"


def _install_home(tmp_path: Path) -> Path:
    """An install root holding exactly what the INSTALL contract declares, and nothing else.

    Every category as a directory, every root entry as a plain file at the root, and every
    ADJACENT derived name beside its base. Those three groups are enough for the whole side
    because the install side relocates nothing, so a home carrying all of them is conforming by
    construction rather than by accident — which is the property the tests below need, since a
    report with nothing in it proves nothing.
    """
    home = tmp_path / "install-home"
    home.mkdir()
    categories = set(layout.category_names(layout.INSTALL))
    for name in categories:
        (home / name).mkdir()
    for name in layout.root_entries(layout.INSTALL):
        if name not in categories:
            (home / name).write_bytes(b"")
    for entry in layout.derived_entries(layout.INSTALL):
        (home / _derived_name(entry)).write_bytes(b"")
    return home


def _relocated_name(side: str) -> tuple[str, str]:
    """A ``name -> category/path`` placement row, i.e. an entry that belongs below the root."""
    return next(
        (name, target)
        for name, target in layout.root_entries(side).items()
        if "/" in target and name not in layout.category_names(side)
    )


def _root_level_relocation(side: str) -> tuple[str, str]:
    """A relocation whose destination is a direct child of the home, so both copies can exist side by side."""
    return next(
        (name, target)
        for name, target in layout.root_entries(side).items()
        if "/" not in target and target != name
    )


def _relocation_under(side: str, category: str) -> tuple[str, str]:
    """A placement row whose destination is inside *category* -- a name the home root must not hold."""
    return next(
        (name, target)
        for name, target in layout.root_entries(side).items()
        if target.startswith(f"{category}/") and name not in layout.category_names(side)
    )


def _head_alias() -> tuple[str, str]:
    """A legacy alias that is a direct child of the home (``whatsapp/session`` is not: it hides behind ``whatsapp``)."""
    return next((alias, canonical) for alias, canonical in layout.LEGACY_ALIASES if "/" not in alias)


@pytest.mark.parametrize("side", _SIDES)
def test_a_home_holding_exactly_the_contract_reports_nothing(tmp_path, side):
    """The contract's own categories and pinned files are the only names a conforming home may carry."""
    report = checker.check_home(side, _contract_home(tmp_path, side))

    assert report.misplaced == ()
    assert report.undeclared == ()
    assert report.duplicates == ()
    assert report.shadows == ()
    assert report.conflicts == ()
    assert report.retired == ()
    assert report.unmanaged == ()
    assert report.legacy == ()
    assert not report.is_failure


def test_a_relocated_entry_left_at_the_root_is_misplaced_and_says_where_it_belongs(tmp_path):
    """A declared placement that is still at the root is the migration not having run yet — the 'we have work to do' bucket."""
    home = _contract_home(tmp_path, layout.PROFILE)
    name, target = _relocated_name(layout.PROFILE)
    (home / name).write_text("{}", encoding="utf-8")

    report = checker.check_home(layout.PROFILE, home)

    assert report.misplaced == (checker.Misplaced(name, "relocated", target),)
    assert report.undeclared == (), "a declared name is never a regression"
    assert report.is_failure
    assert target in report.render(), "the report has to name the destination, not just the violation"


def test_a_name_in_no_table_is_undeclared(tmp_path):
    """A subsystem that dropped a file at the home root and told nobody is the regression this bucket exists for."""
    home = _contract_home(tmp_path, layout.PROFILE)
    (home / "a-file-no-table-accounts-for").write_text("x", encoding="utf-8")

    report = checker.check_home(layout.PROFILE, home)

    assert report.undeclared == ("a-file-no-table-accounts-for",)
    assert report.misplaced == ()
    assert report.is_failure


@pytest.mark.parametrize("side", _SIDES)
def test_an_unmanaged_entry_is_reported_without_failing_the_home(tmp_path, side):
    """The operator's own files are named for the reader and excluded from the verdict; a validator that failed on ``.git`` would be ignored."""
    home = _contract_home(tmp_path, side)
    unmanaged = layout.UNMANAGED_ENTRIES[side][0]
    (home / unmanaged).mkdir()

    report = checker.check_home(side, home)

    assert report.unmanaged == (unmanaged,)
    assert unmanaged not in report.undeclared
    assert report.misplaced == ()
    assert not report.is_failure


def test_a_legacy_alias_is_reported_only_when_populated(tmp_path):
    """Empty is not legacy use. Install scaffolding and a manual ``mkdir`` both create bare stubs, and honouring one shadows the canonical path with a directory holding no data (the #27602 pairing-store regression). So the EMPTY case must be silent and the populated case must be named — which is why the rule lives in ``hermes_constants._legacy_path_has_content`` and is imported rather than reimplemented."""
    home = _contract_home(tmp_path, layout.PROFILE)
    alias, canonical = _head_alias()
    (home / alias).mkdir()

    empty_report = checker.check_home(layout.PROFILE, home)
    assert empty_report.legacy == ()
    assert empty_report.undeclared == (), "a legacy name is a known name, not a regression"
    assert not empty_report.is_failure

    (home / alias / "screenshot.png").write_bytes(b"")
    populated_report = checker.check_home(layout.PROFILE, home)

    assert populated_report.legacy == (checker.Legacy(alias, canonical),)
    assert canonical in populated_report.render()
    assert not populated_report.is_failure, "the migration retires a legacy path, not the reader of this report"


@pytest.mark.parametrize("side", _SIDES)
def test_a_missing_home_reports_nothing_rather_than_raising(tmp_path, side):
    """A fresh install legitimately has no profile yet, so the check has to be runnable exactly when there is nothing to report."""
    report = checker.check_home(side, tmp_path / "no-such-home")

    assert not report.home_exists
    assert (report.misplaced, report.undeclared, report.unmanaged, report.legacy) == ((), (), (), ())
    assert not report.is_failure
    assert "nothing to report" in report.render()


def test_the_kanban_locks_are_derived_and_adjacent_on_the_data_side(tmp_path):
    """The data root's two kanban locks are siblings of the database they guard.

    ``kanban_db_connect`` derives each name from the database path itself
    (``db_path.with_name(db_path.name + ".init.lock" / ".dispatch.lock")``), so the
    lock is resolvable only next to the thing it guards. A data home carrying them
    beside ``kanban.db`` is therefore CONFORMING, and a report that called them
    undeclared — a regression nobody had to fix — or misplaced — a directive to move
    the guard away from the database it protects — would be wrong in both directions.
    """
    side = layout.DATA
    row = next((entry for entry in layout.derived_entries(side) if entry.category is None), None)
    assert row is not None, "the data side declares no ADJACENT derived row, so the kanban locks are unclassified"
    base = row.base

    home = _contract_home(tmp_path, side)
    # The two names the derivation actually produces, appended to the table's own base.
    # Nothing about the expected disposition is spelled here, so a table edit that moved
    # these locks out of ADJACENT fails this test instead of quietly agreeing with it.
    lock_names = (f"{base}.init.lock", f"{base}.dispatch.lock")
    for name in lock_names:
        (home / name).write_bytes(b"")
        assert layout.classify_derived(side, name) == (None, base), (
            f"{name!r} is not declared ADJACENT to its base {base!r}"
        )

    report = checker.check_home(side, home)

    assert report.undeclared == (), "an adjacent derived name is a known name, not a regression"
    assert report.misplaced == (), "a lock is never relocated away from the database it guards"
    assert not report.is_failure


def test_the_render_is_byte_identical_across_two_checks_of_one_home(tmp_path):
    """A report is read repeatedly and diffed between runs; ordering that follows the directory listing would make every diff noise."""
    home = _contract_home(tmp_path, layout.PROFILE)
    relocated, target = _relocated_name(layout.PROFILE)
    (home / relocated).write_text("{}", encoding="utf-8")
    (home / "zzz-another-undeclared").write_text("x", encoding="utf-8")
    (home / layout.UNMANAGED_ENTRIES[layout.PROFILE][0]).mkdir()
    alias, _canonical = _head_alias()
    (home / alias).mkdir()
    (home / alias / "data.bin").write_bytes(b"")

    first = checker.check_home(layout.PROFILE, home)
    second = checker.check_home(layout.PROFILE, home)

    assert first == second
    assert first.render() == second.render()
    assert first.misplaced[0].belongs == target, "the report has real findings, so stability is not vacuous"
    assert first.undeclared == tuple(sorted(first.undeclared))


def test_a_category_that_is_a_file_is_reported_rather_than_excused_by_its_declaration(tmp_path):
    """A declared NAME is not a declared KIND. A home whose ``cache`` is a regular file cannot cache anything, and the category check is the only thing that says so."""
    categories = layout.category_names(layout.PROFILE)
    broken = categories[0]
    home = _contract_home(tmp_path, layout.PROFILE, skip=frozenset({broken}))
    (home / broken).write_text("not a directory", encoding="utf-8")

    report = checker.check_home(layout.PROFILE, home)

    assert report.misplaced == (checker.Misplaced(broken, "not-a-directory", broken),)
    assert broken not in report.undeclared
    assert report.is_failure


def test_a_half_done_migration_is_not_mistaken_for_a_finished_one(tmp_path):
    """Root copy plus destination is the state a migration leaves when it stops halfway. The root copy is the stale one, so the report must still call it misplaced."""
    name, target = _root_level_relocation(layout.PROFILE)
    home = _contract_home(tmp_path, layout.PROFILE)
    destination = home / target
    destination.mkdir(exist_ok=True)
    (destination / "migrated.txt").write_text("already moved", encoding="utf-8")
    (home / name).write_text("stale root copy", encoding="utf-8")

    report = checker.check_home(layout.PROFILE, home)

    assert (destination / "migrated.txt").is_file(), "the destination is populated, which is what makes this look finished"
    assert report.misplaced == (checker.Misplaced(name, "relocated", target),)
    assert report.is_failure


def test_a_root_entry_renamed_into_a_category_is_relocated_not_excused_as_one(tmp_path):
    """The bucket stays honest for a row whose destination is itself a declared CATEGORY.

    ``pending_messages`` -> ``pending-messages`` renames the entry, and the migration does
    relocate it (``category_relocations`` returns it for that category), so a copy at the root
    is a home the migration has not reached and ``misplaced`` is the true verdict -- not a
    violation invented by a validator that read a rename as a no-op. What the row must NOT
    become is a category: a declared category is exempt from the check by its name, so
    reclassifying it would exempt the root spelling too, and a stray file written back to the
    root would go unreported -- the check bought silence by giving up the only thing it is for.
    Asserted as a RELATIONSHIP, so the row keeps failing this if either table is edited.
    """
    name, target = next(
        (entry, mapped)
        for entry, mapped in layout.root_entries(layout.PROFILE).items()
        if mapped in layout.category_names(layout.PROFILE) and entry not in layout.category_names(layout.PROFILE)
    )
    assert not layout.is_category(layout.PROFILE, name), "the old spelling is not the category"
    assert layout.classify(layout.PROFILE, name) == (target, target)

    home = _contract_home(tmp_path, layout.PROFILE)
    (home / name).mkdir()
    (home / name / "pending-abc.json").write_text("{}", encoding="utf-8")

    report = checker.check_home(layout.PROFILE, home)

    assert report.misplaced == (checker.Misplaced(name, "relocated", target),)
    assert report.undeclared == (), "a declared relocation is a known name, not a regression"
    assert not layout.undeclared_entries(layout.PROFILE, [name])


def test_the_two_buckets_the_relocation_fixes_must_keep_catching_their_own_failures(tmp_path):
    """What a naming fix must not cost: a name no table accounts for, and a declared entry
    scattered at the root, are the two verdicts this validator exists to produce."""
    side, category = layout.PROFILE, "cache"
    home = _contract_home(tmp_path, side)
    (home / "a-file-no-table-accounts-for").write_text("x", encoding="utf-8")
    # An entry the contract places under cache/, written back to the root instead.
    name, target = _relocation_under(side, category)

    report = checker.check_home(side, home)

    assert report.undeclared == ("a-file-no-table-accounts-for",)
    # A home that ALSO holds the stray placement is not clean, and the stray one is named.
    (home / name).write_text("scattered", encoding="utf-8")
    scattered = checker.check_home(side, home)

    assert scattered.undeclared == ("a-file-no-table-accounts-for",)
    assert scattered.misplaced == (checker.Misplaced(name, "relocated", target),)
    assert scattered.is_failure and report.is_failure


def test_a_plain_install_root_file_is_not_a_relocation_into_state(tmp_path):
    """The regression this side exists to fix, and the whole reason for it.

    Pointed at a real install root, the validator had no INSTALL tables to read, so it read the
    name through the DATA side's, where ``install_id`` was declared at ``state/install_id`` — so on
    the install root, where the root spelling is the correct answer, it reported it
    ``misplaced, belongs at state/…`` and told the operator to move the identity file of a live
    install into a directory it does not have.

    Both halves of that answer had to go, because the wrong verdict was reachable only while the
    other root still claimed the name: the data side declares no ``state/`` destination for it at
    all, and the install side owns it where it lives. So a name one root declares cannot be handed
    a verdict the other root contradicts.

    So the claim is about the two verdicts, and it is asserted from the table so it keeps
    holding if the install side grows entries: a plain root file on this side classifies to
    itself, which means neither bucket can fire. If a future row genuinely relocates one, the
    ``misplaced`` verdict below becomes the correct answer and this test is what says so — which
    is why the probe is every IN-PLACE row rather than every non-category row, so a name the
    install side deliberately places inside ``cache/`` cannot be counted as a plain root file.
    """
    plain = [
        name
        for name, target in layout.root_entries(layout.INSTALL).items()
        if target == name and name not in layout.category_names(layout.INSTALL)
    ]
    assert plain, "the install side declares no plain root file, so this proves nothing"

    home = _install_home(tmp_path)
    assert checker.check_home(layout.INSTALL, home).is_failure is False

    for name in plain:
        assert layout.classify(layout.INSTALL, name) == (name, name), (
            f"{name!r} is declared where it already lives, so it must not resolve to a "
            f"destination the install root does not have"
        )
    report = checker.check_home(layout.INSTALL, home)
    assert report.misplaced == ()
    assert report.undeclared == ()
    # The ADJACENT lock comes along for the ride: a guard beside the identity it protects is a
    # known name on this side, and a report that called it undeclared would be crying wolf on
    # every install that has ever published an identity.
    locks = [_derived_name(entry) for entry in layout.derived_entries(layout.INSTALL)]
    assert locks, "the install side declares no derived name, so the lock is unexercised"
    for name in locks:
        assert (home / name).is_file(), f"{name!r} was not built into the synthetic root"
        assert name not in report.undeclared, (
            f"{name!r} is derived from a declared entry, so it is a known name"
        )
        assert name not in {entry.name for entry in report.misplaced}, (
            "an ADJACENT derived name is never reported as misplaced: the verdict to give it "
            "is 'stays where it is', which is not a thing this report can say"
        )


def test_an_install_root_reports_one_undeclared_and_one_misplaced_entry(tmp_path):
    """Both buckets firing on one install root, side by side, on the INSTALL side.

    The two verdicts are what the validator is for, and the install side reaches them through
    the same table-driven buckets as the other two — there is no branch on ``side`` in
    ``check_home`` for it to take a different route. Both offenders are named from the tables
    rather than written out, so this keeps testing the mechanism when the inventory grows:

    * ``undeclared`` — a name no table accounts for, the regression bucket.
    * ``misplaced`` — a declared CATEGORY that is a regular file. Not a relocation, because the
      install side has none: this side is how a home is checked for a category that cannot be
      the kind of thing its own table calls it, which is the verdict that stays available when
      every other one is out of reach.
    """
    home = _install_home(tmp_path)
    (home / "a-file-no-table-accounts-for").write_text("x", encoding="utf-8")
    broken = layout.category_names(layout.INSTALL)[0]
    (home / broken).rmdir()
    (home / broken).write_text("not a directory", encoding="utf-8")

    report = checker.check_home(layout.INSTALL, home)

    assert report.undeclared == ("a-file-no-table-accounts-for",)
    assert report.misplaced == (checker.Misplaced(broken, "not-a-directory", broken),)
    assert broken not in report.undeclared, "a declared category is a known name, not a regression"
    assert report.is_failure
    assert "a-file-no-table-accounts-for" in report.render()
    assert broken in report.render()


# --- duplicates, shadows, the conflict journal and the retired list (TD-23) ---------------
#
# The three pairs this section was written against were measured on a live profile: one
# relocation populated on both sides (``telemetry``), one orphan address no resolver returns
# (``runtime``/``state/runtime``) and one cross-sided collision no table covers
# (``bot_relay``/``state/bot_relay``). Every fixture below picks its names from the tables the
# same way, because a test that hardcoded one pair would keep passing after the pair moved.


def _populate(path: Path) -> None:
    """Give *path* content in the shape it already has: a file, or a file inside a directory."""
    if path.is_dir():
        (path / "content.bin").write_bytes(b"x")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


def _relocated_row(side: str) -> tuple[str, str]:
    """A placement row that actually moves its name -- not an identity row."""
    return next((name, target) for name, target in sorted(layout.root_entries(side).items()) if target != name)


def _unowned_category(side: str) -> str:
    """A declared category no wildcard second-level row owns wholesale, so it is safe to descend."""
    owned = {
        row.path.strip("/").split("/", 1)[0]
        for row in deep.deep_entries(side)
        if row.path.strip("/").endswith("/*")
    }
    return next(name for name in layout.category_names(side) if name not in owned)


def _declared_name_belonging_elsewhere(side: str, category: str) -> str:
    """A declared home-root name whose destination is NOT under *category* and is not placed anywhere.

    The exclusion set is the CHECKER's own, not a second copy of it: the fixture's job is to
    produce a path the module really considers unplaced, and a test that re-derived that set
    would be asserting against its own arithmetic.
    """
    _names, placed, _owned = checker._shadow_sets()
    return next(
        name
        for name, target in sorted(layout.root_entries(side).items())
        if name != category
        and target.split("/", 1)[0] != category
        and f"{category}/{name}" not in placed
    )


def test_a_relocation_populated_on_both_sides_is_a_duplicate_and_names_the_served_copy(tmp_path):
    """Two populated copies of one relocation, and the resolver serves the root one.

    ``telemetry`` was the live case: ``logs/layout-conflicts.json`` says the migration refused to
    merge, and ``root-copy-wins`` means the disk serves the copy the contract calls misplaced. The
    report has to say WHICH copy a reader gets, or "duplicate" understates it -- moving the
    destination is not the fix when the root copy is the live one.
    """
    side = layout.PROFILE
    home = _contract_home(tmp_path, side)
    name, target = _relocated_row(side)
    _populate(home / name)
    _populate(home / target)

    report = checker.check_home(side, home)

    assert report.duplicates == (checker.Duplicate(name, target, name),)
    assert report.is_failure
    assert target in report.render(), "the report has to name the destination, not just the pair"
    assert report.as_dict()["duplicates"] == [
        {"name": name, "destination": target, "serves": name}
    ]


def test_one_populated_copy_is_not_a_duplicate(tmp_path):
    """The half-done migration must stay a ``misplaced`` finding and not become a duplicate.

    Both conditions are load-bearing: an empty destination is a stub the migration created, and
    calling that state "two copies" would make every started move look like a merge conflict.
    """
    side = layout.PROFILE
    home = _contract_home(tmp_path, side)
    name, _target = _relocated_row(side)
    _populate(home / name)

    report = checker.check_home(side, home)

    assert report.duplicates == ()
    assert [entry.name for entry in report.misplaced] == [name]


def test_a_declared_name_under_a_category_it_does_not_belong_to_is_a_shadow(tmp_path):
    """The orphan a re-relocation leaves: a former destination, addressless, at depth 2.

    Invisible to every other bucket because the validator never walks below the root, and it is
    exactly the shape ``state/runtime`` had on the live profile.
    """
    side = layout.PROFILE
    home = _contract_home(tmp_path, side)
    category = _unowned_category(side)
    name = _declared_name_belonging_elsewhere(side, category)
    (home / category / name).mkdir()

    report = checker.check_home(side, home)

    assert report.shadows == (checker.Shadow(f"{category}/{name}", name),)
    assert report.is_failure
    assert f"{category}/{name}" in report.render()
    assert report.as_dict()["shadows"] == [{"path": f"{category}/{name}", "declared_by": name}]


def test_a_retired_path_is_still_reported_and_stops_being_a_failure(tmp_path, monkeypatch):
    """A retired row is a decision, not silence: the line moves buckets and is still printed."""
    side = layout.PROFILE
    home = _contract_home(tmp_path, side)
    category = _unowned_category(side)
    name = _declared_name_belonging_elsewhere(side, category)
    (home / category / name).mkdir()
    row = layout.RetiredPath(f"{category}/{name}", "the operator keeps the old copy", "2026-11-12")
    monkeypatch.setattr(layout, "retired_paths", lambda s: (row,) if s == side else ())

    report = checker.check_home(side, home)

    assert report.shadows == ()
    assert report.retired == (checker.Retired(row.path, row.reason),)
    assert not report.is_failure
    assert row.path in report.render(), "retired is a decision, not a second way to hide a path"


def test_a_declared_second_level_path_is_not_a_shadow_of_its_own_basename(tmp_path):
    """A declared deep row is PLACED: the path it names is where it belongs by definition."""
    side = layout.PROFILE
    home = _contract_home(tmp_path, side)
    names = checker._shadow_sets()[0]
    row = next(
        entry
        for entry in deep.deep_entries(side)
        if not entry.path.endswith("/*") and entry.path.rsplit("/", 1)[-1] in names
    )
    (home / row.path).mkdir(parents=True)

    report = checker.check_home(side, home)

    assert report.shadows == (), f"{row.path!r} is a declared second-level path, not an orphan"


def test_a_declared_subgroup_is_not_a_shadow_even_when_its_name_is_declared_elsewhere(tmp_path):
    """``cache/models`` is placed as a grouping, so the collision with a category name is not a finding.

    Without the subcategory half of the exclusion set this fires, because ``models`` IS a declared
    name on the data side -- the exact false positive that would make the arm useless.
    """
    side = layout.PROFILE
    home = _contract_home(tmp_path, side)
    subcategory = deep.subcategories(side)[0]
    (home / subcategory.name).mkdir(parents=True, exist_ok=True)

    report = checker.check_home(side, home)

    assert report.shadows == ()


def test_a_wildcard_row_owns_its_category_so_its_children_are_never_shadows(tmp_path):
    """``skills/*`` says the category's children are the feature's, not the contract's."""
    side = layout.PROFILE
    owned = next(
        row.path.strip("/")[:-2]
        for row in deep.deep_entries(side)
        if row.path.strip("/").endswith("/*")
    )
    home = _contract_home(tmp_path, side)
    declared = next(name for name in sorted(checker._shadow_sets()[0]) if name)
    (home / owned / declared).mkdir()

    report = checker.check_home(side, home)

    assert report.shadows == ()


def test_a_linked_category_is_judged_by_name_and_never_walked_into(tmp_path):
    """``lsp`` and ``pets`` are junctions into a shared tree; their children are not this home's."""
    side = layout.PROFILE
    home = _contract_home(tmp_path, side)
    category = _unowned_category(side)
    name = _declared_name_belonging_elsewhere(side, category)
    outside = tmp_path / "a-shared-tree"
    outside.mkdir()
    (outside / name).mkdir()
    (home / category).rmdir()
    try:
        os.symlink(outside, home / category, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this host cannot create a directory symlink without elevation")

    report = checker.check_home(side, home)

    assert report.shadows == ()


def test_the_frozen_conflict_journal_is_reported_without_failing_the_home(tmp_path):
    """The journal is written on every CLI start and read by nobody; this is the reader.

    It is the REASON behind a duplicate, not a second verdict: the duplicate is what fails the
    home, and counting the same pair twice would make the verdict line a lie.
    """
    home = _contract_home(tmp_path, layout.PROFILE)
    lines = ["b (protected: r; destination y)", "a (protected: r; destination y)"]
    (home / "logs" / CONFLICT_JOURNAL_NAME).write_text(
        json.dumps({"conflicts": lines}), encoding="utf-8"
    )

    report = checker.check_home(layout.PROFILE, home)

    assert report.conflicts == ("a (protected: r; destination y)", "b (protected: r; destination y)")
    assert not report.is_failure
    assert "protected" in report.render()


@pytest.mark.parametrize(
    "content",
    ["{not json", json.dumps({"conflicts": "not a list"}), json.dumps([1, 2])],
    ids=["truncated", "wrong-type", "not-an-object"],
)
def test_a_journal_this_check_cannot_read_is_silence_rather_than_a_crash(tmp_path, content):
    """A half-written journal is caught mid-write by design; failing a home over it would be worse than silence."""
    home = _contract_home(tmp_path, layout.PROFILE)
    (home / "logs" / CONFLICT_JOURNAL_NAME).write_text(content, encoding="utf-8")

    report = checker.check_home(layout.PROFILE, home)

    assert report.conflicts == ()
    assert not report.is_failure


def test_an_empty_directory_at_the_root_is_still_undeclared(tmp_path):
    """A bare stub no table declares is the residue a test run against a real home leaves."""
    home = _contract_home(tmp_path, layout.PROFILE)
    (home / "stub-from-a-test-run").mkdir()

    report = checker.check_home(layout.PROFILE, home)

    assert report.undeclared == ("stub-from-a-test-run",)
    assert report.is_failure
