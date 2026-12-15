"""One receipt store, one spelling: update, pm and hand-off writers ask the contract; a
profile-scoped HERMES_HOME must not move it."""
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
    written = update_handoff.write_handoff({"update_id": "contract-test"})
    assert written.parent == expected


def test_profile_scoped_home_still_files_at_the_data_root(tmp_path, monkeypatch):
    profile = tmp_path / "profiles" / "work"
    profile.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(profile))

    assert update_receipt.receipts_dir() == tmp_path / "logs" / "update_receipts"
    # The legacy per-profile copy stays readable but is never where a writer puts a new receipt.
    assert update_receipt._legacy_profile_receipt_dir() == profile / "logs" / "update_receipts"
    assert update_receipt._receipt_stores()[0] == update_receipt.receipts_dir()


def test_row_destination_differs_from_its_name():
    """A ``name -> name`` row would exempt the root spelling; this one has to be a relocation."""
    assert layout.root_entries(layout.DATA)["update_receipts"] != "update_receipts"
