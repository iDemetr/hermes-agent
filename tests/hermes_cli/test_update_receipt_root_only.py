"""The receipt store is install-wide: the data root writes, a profile copy is legacy.

TD-4: one ``hermes -p <name> update`` (and ``pm`` sync) writes
``<data root>/logs/update_receipts/`` and nothing under
``profiles/<name>/logs/update_receipts/``. The legacy profile spelling stays
readable only when the root store has no answer, and is never rewritten.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

import hermes_cli.update_receipt as receipts
from pm import receipt as pm_receipt


@pytest.fixture()
def sticky_profile(tmp_path, monkeypatch):
    """A named profile selected through HERMES_HOME, with the data root above it."""
    data_root = tmp_path / ".hermes"
    profile = data_root / "profiles" / "research"
    profile.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(profile))
    with receipts.update_receipt_scope():
        yield data_root, profile


def _stores(data_root: Path, profile: Path) -> tuple[Path, Path]:
    return data_root / "logs" / "update_receipts", profile / "logs" / "update_receipts"


def test_sticky_profile_update_writes_the_root_store_only(sticky_profile):
    data_root, profile = sticky_profile
    root_store, profile_store = _stores(data_root, profile)

    receipts.begin_update_receipt()
    path = receipts.finalize_update_receipt("success")

    assert path is not None and path.parent == root_store
    assert (root_store / "latest.json").is_file()
    assert not profile_store.exists()
    assert receipts.read_latest_receipt()["outcome"] == "success"


def test_a_newer_legacy_pointer_never_beats_the_root(sticky_profile):
    data_root, profile = sticky_profile
    root_store, profile_store = _stores(data_root, profile)
    root_store.mkdir(parents=True)
    profile_store.mkdir(parents=True)
    (root_store / "latest.json").write_text(
        json.dumps({"update_id": "root", "outcome": "success"}), encoding="utf-8"
    )
    legacy = profile_store / "latest.json"
    legacy.write_text(json.dumps({"update_id": "legacy", "outcome": "success"}), encoding="utf-8")
    future = time.time() + 3600
    os.utime(legacy, (future, future))

    assert receipts.read_latest_receipt()["update_id"] == "root"


def test_legacy_profile_copy_is_read_only_when_root_has_no_pointer(sticky_profile):
    data_root, profile = sticky_profile
    root_store, profile_store = _stores(data_root, profile)
    profile_store.mkdir(parents=True)
    legacy = profile_store / "latest.json"
    payload = json.dumps({"update_id": "legacy", "outcome": "success"})
    legacy.write_text(payload, encoding="utf-8")

    assert receipts.read_latest_receipt()["update_id"] == "legacy"
    assert not (root_store / "latest.json").exists()
    assert legacy.read_text(encoding="utf-8") == payload


def test_action_reader_prefers_the_root_over_a_newer_legacy_archive(sticky_profile):
    data_root, profile = sticky_profile
    root_store, profile_store = _stores(data_root, profile)
    root_store.mkdir(parents=True)
    profile_store.mkdir(parents=True)
    action_id = "a" * 32
    (root_store / "update_20260101_000000_1_root.json").write_text(
        json.dumps({"update_id": "root", "action_id": action_id, "outcome": "success"}),
        encoding="utf-8",
    )
    legacy = profile_store / "update_20260102_000000_1_legacy.json"
    legacy.write_text(
        json.dumps({"update_id": "legacy", "action_id": action_id, "outcome": "success"}),
        encoding="utf-8",
    )
    future = time.time() + 3600
    os.utime(legacy, (future, future))

    assert receipts.read_receipt_for_action(action_id)["update_id"] == "root"


def test_pm_sync_under_a_sticky_profile_writes_the_root_store(sticky_profile):
    data_root, profile = sticky_profile
    root_store, profile_store = _stores(data_root, profile)

    pm_receipt.begin("sync")
    path = pm_receipt.finalize("ok")

    assert path is not None and path.parent == root_store
    assert json.loads((root_store / "latest.json").read_text(encoding="utf-8"))["kind"] == "sync"
    assert not profile_store.exists()
