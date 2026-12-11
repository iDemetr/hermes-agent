"""One receipt store, one spelling: the update, pm and hand-off writers ask the contract.

Regression for TD-5 step 6: ``hermes_cli.update_receipt``, ``pm.receipt`` and
``hermes_cli.update_handoff`` each built ``<data root>/logs/update_receipts`` by hand, as did three
Electron modules and both desktop-update shims. A destination copied into eleven call sites can
drift in any one of them, and the reader that then finds nothing is ``hermes pm status``, the
desktop belt, or the update's own post-swap reconciliation.

These assert the RELATIONSHIP (each writer resolves the declared row) rather than a frozen string,
plus the placement that matters: an update is install-wide, so a profile-scoped ``HERMES_HOME``
must not move the store into that profile.
"""
from __future__ import annotations

import pytest

import hermes_constants
import hermes_home_layout as layout
from hermes_cli import update_handoff, update_receipt
from hermes_cli.home_data_layout import contract_relpaths
from pm import receipt as pm_receipt


def test_every_writer_resolves_the_declared_row():
    declared = contract_relpaths("update_receipts", side=layout.DATA)[0]
    expected = hermes_constants.get_default_hermes_root() / declared

    assert update_receipt.receipts_dir() == expected
    assert pm_receipt._receipt_dir() == expected
    # The hand-off writes beside the other receipts and returns the path it wrote.
    written = update_handoff.write_handoff({"update_id": "contract-test"})
    assert written.parent == expected


def test_profile_scoped_home_still_files_at_the_data_root(tmp_path, monkeypatch):
    profile = tmp_path / "profiles" / "work"
    profile.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(profile))

    assert update_receipt.receipts_dir() == tmp_path / "logs" / "update_receipts"
    # The pre-move per-profile copy stays READABLE (an install that has not migrated keeps its
    # history), and is never where a writer puts a new receipt.
    assert update_receipt._legacy_profile_receipt_dir() == profile / "logs" / "update_receipts"
    assert update_receipt._receipt_stores()[0] == update_receipt.receipts_dir()


def test_row_destination_differs_from_its_name():
    """A ``name -> name`` row would exempt the root spelling; this one has to be a relocation."""
    assert layout.root_entries(layout.DATA)["update_receipts"] != "update_receipts"
