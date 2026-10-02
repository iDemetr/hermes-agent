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

from pathlib import Path

import pytest

import hermes_home_layout as layout
import hermes_home_layout_check as checker

_SIDES = (layout.PROFILE, layout.DATA)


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
