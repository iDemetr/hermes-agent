"""The layout migration leaves a receipt a person can read, and the validator knows its name.

Two things are pinned here, and they are the same thing seen from two ends. The
receipt is written at the data root by a run that actually moved something, so the
first question a validator asks about it -- "who put that there?" -- is answered by
the migration itself, and the contract has to know the name or the validator reports
the fix as the regression. It therefore lives in a THIRD bucket, declared and inert:
``DATA_ROOT_MARKERS``, neither ``DATA_ROOT_IDENTITY_FILES`` (whose members are all
read by code) nor ``UNMANAGED_ENTRIES`` (whose members Hermes does not create).

Every expectation is built from the contract's own tables -- the rows
``category_relocations`` returns, the relpaths ``MACHINE_PAYLOAD`` declares, the
pinned files, the ADJACENT derived rows -- and never from a literal name. A receipt
that hard-codes a list of moved things is a second source of truth about the layout,
which is the exact failure this series exists to end, so a test that asserted against
literals would be asserting the second source of truth is correct.
"""

from __future__ import annotations

from pathlib import Path

import hermes_home_layout as layout
import hermes_home_layout_check as checker
from hermes_cli import layout_migration as migration
from hermes_cli.layout_migration import (
    MACHINE_PAYLOAD,
    RECEIPT_NAME,
    category_relocations,
    migrate_data_root,
    migrate_machine_root,
    render_layout_receipt,
    write_layout_receipt,
)

_STAMP = "20260930-141203"


def _receipt(root: Path) -> str:
    return (root / RECEIPT_NAME).read_text(encoding="utf-8")


def _leftovers(root: Path) -> list[str]:
    return sorted(entry.name for entry in root.iterdir())


def _data_root_with_every_relocation(tmp_path: Path) -> Path:
    """A data root holding, at its root, every entry the contract relocates."""
    root = tmp_path / "current"
    root.mkdir()
    for entry in category_relocations(layout.DATA):
        path = root / entry.relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry.relpath, encoding="utf-8")
    return root


def test_a_converging_migration_writes_a_receipt_naming_every_move_it_made(tmp_path):
    """The receipt has to name what moved, by the contract's own names -- not a hand-written list."""
    root = _data_root_with_every_relocation(tmp_path)
    placements = layout.root_entries(layout.DATA)
    payload = tuple(entry.relpath for entry in MACHINE_PAYLOAD)
    relocations = tuple(entry.relpath for entry in category_relocations(layout.DATA))
    assert relocations and payload, "the contract declares no move for the receipt to record"

    report = migrate_data_root(root)
    text = _receipt(root)

    assert report.changed
    for name in relocations:
        assert f"`{name}`" in text, f"{name} moved and the receipt does not name it"
        assert f"`{placements[name]}`" in text, f"{name} has no declared destination in the receipt"
    for name in payload:
        assert f"`{name}`" in text, f"{name} moved onto the install side and the receipt omits it"


def test_a_no_op_migration_does_not_rewrite_the_receipt(tmp_path):
    """A converged run has nothing to record, so it must not touch the file at all.

    Not "rewrites it identically": a receipt that is rewritten on every start is a
    receipt nobody can diff, and the timestamp would churn in the operator's working
    tree for a run that moved nothing.
    """
    root = tmp_path / "current"
    root.mkdir()
    assert not migrate_data_root(root).changed
    assert _leftovers(root) == [], f"a no-op run left {sorted(_leftovers(root))} behind"

    # And an existing receipt survives a no-op run byte for byte.
    sentinel = "# written by an earlier run\n"
    (root / RECEIPT_NAME).write_text(sentinel, encoding="utf-8")
    assert not migrate_data_root(root).changed
    assert _receipt(root) == sentinel


def test_the_receipt_is_written_atomically_and_a_refusal_leaves_nothing_behind(tmp_path, monkeypatch):
    """One ``os.replace`` publishes the file, so a reader never sees half a receipt.

    The temp file matters as much as the replace: it is staged AT the data root, and
    a temp that survived there would be a name no table accounts for -- the one
    regression this series must not introduce while fixing the others.
    """
    root = tmp_path / "current"
    root.mkdir()

    assert write_layout_receipt(root, stamp=_STAMP)
    assert _leftovers(root) == [RECEIPT_NAME], "the staged temp file outlived the write"

    def refuse(*_args, **_kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(migration.os, "replace", refuse)

    # A layout repair must not fail a CLI start over a receipt.
    assert write_layout_receipt(root, stamp=_STAMP) is False
    assert _leftovers(root) == [RECEIPT_NAME], "a refused write left its temp file at the root"


def test_a_declared_marker_is_declared_but_inert_and_never_a_failure(tmp_path):
    """The third bucket: not identity (no code reads it), not unmanaged (Hermes writes it).

    Both existing buckets would be a false statement about the contract -- an identity
    member is load-bearing and an unmanaged member is not Hermes's -- so the receipt
    gets the one disposition that is actually true of it, and is reported under it
    rather than excused by silence.
    """
    side = layout.DATA
    assert set(layout.markers(side)) == {RECEIPT_NAME}, (
        "the declaration and the writer name different files, so the receipt the "
        "migration writes is undeclared"
    )
    for name in layout.markers(side):
        assert layout.is_marker(side, name)
        assert not layout.is_marker(layout.PROFILE, name), "a marker of one side is not a marker of both"
        assert name not in layout.identity_files(side), "no code reads a marker, so it is not identity"
        assert not layout.is_unmanaged(side, name), "Hermes writes a marker, so it is not unmanaged"
        assert layout.undeclared_entries(side, [name]) == (), "a declared name is not a regression"

    home = tmp_path / "current"
    home.mkdir()
    for name in layout.markers(side):
        (home / name).write_text("receipt\n", encoding="utf-8")

    report = checker.check_home(side, home)

    assert report.markers == tuple(sorted(layout.markers(side)))
    assert report.undeclared == (), "a declared marker must not land in the failure bucket"
    assert report.unmanaged == (), "a declared marker is Hermes's own file, not the operator's"
    assert report.misplaced == ()
    assert not report.is_failure
    assert RECEIPT_NAME in report.render(), "a marker the validator knows should still be shown"


def test_the_receipt_is_byte_stable_when_the_timestamp_is_held_fixed():
    """Everything but the run's clock is a fact, so everything but the clock is comparable.

    The timestamp is passed in rather than read inside the renderer, which is the
    only reason a byte comparison can mean anything -- and the point of the comparison
    is that a contract row added tomorrow shows up here as a changed receipt instead of
    silently going unrecorded.
    """
    first = render_layout_receipt(stamp=_STAMP, machine_marker=True)
    second = render_layout_receipt(stamp=_STAMP, machine_marker=True)

    assert first == second
    assert first.encode("utf-8") == second.encode("utf-8")
    assert first.count(_STAMP) == 1, "the timestamp appears once, as the one varying line"
    # Nothing else varies: swap the stamp and the rest of the document is identical.
    assert first.replace(_STAMP, "OTHER") == render_layout_receipt(stamp="OTHER", machine_marker=True)


def test_the_receipt_records_the_machine_marker_only_when_one_was_written(tmp_path):
    """``.machine-root-migrated.json`` is a convergence marker; the receipt is the record.

    The two are not the same file and must not be confused: the marker is JSON on the
    install side and is what a later run could branch on, while the receipt is prose at
    the data root that NAMES the marker rather than standing in for it.
    """
    assert RECEIPT_NAME != migration.MARKER_NAME, "the two files must be distinguishable by name"
    written = _split_install(tmp_path / "written")
    reported = _split_install(tmp_path / "unwritten")

    assert migrate_machine_root(*written).changed
    assert migrate_machine_root(*reported, write_marker=False).changed
    # The named marker is where it says it is, and the receipt is a different file.
    assert (written[0] / migration.MARKER_NAME).is_file()
    assert (reported[0] / migration.MARKER_NAME).is_file() is False

    assert f"`{migration.MARKER_NAME}`" in _receipt(written[1])
    assert f"`{migration.MARKER_NAME}`" not in _receipt(reported[1])


def _split_install(base: Path) -> tuple[Path, Path]:
    """An install root and a data root, the latter holding one machine-payload entry."""
    install_root, data_root = base / "appdata" / "hermes", base / "userdata" / "current"
    (install_root / "hermes-agent").mkdir(parents=True)
    (data_root / "bin").mkdir(parents=True)
    (data_root / "bin" / "hermes.exe").write_text("launcher", encoding="utf-8")
    return install_root, data_root

