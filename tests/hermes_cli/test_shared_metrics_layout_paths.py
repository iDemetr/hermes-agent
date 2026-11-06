"""Every shared-metrics reader resolves ``telemetry`` through the layout contract.

The contract moved the directory to ``state/telemetry``. A reader that joins the old root
spelling does not merely read the wrong place: it recreates a legacy ``telemetry/`` directory
on a profile whose data has already been migrated, which is how the drift stayed invisible.
These tests pin the store, the process latches, the update latches and the parked receipt to
the contract path for a profile that has ONLY ``state/telemetry``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hermes_cli import update_receipt
from hermes_cli.observability import shared_metrics_engagement as engagement
from hermes_cli.observability import shared_metrics_process as process_metrics
from hermes_cli.observability import shared_metrics_update as update_metrics
from hermes_cli.observability.shared_metrics_desktop import ONBOARDING_LATCH_DIRNAME

TODAY = "2026-11-06"


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    """A migrated profile: its telemetry is under state/, nothing is left at the root."""
    profile = tmp_path / "home"
    (profile / "state" / "telemetry" / "shared_metrics").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(profile))
    return profile


def _migrated(home: Path) -> Path:
    return home / "state" / "telemetry" / "shared_metrics"


def _assert_no_legacy_root(home: Path) -> None:
    assert not (home / "telemetry").exists(), "a reader recreated the pre-contract telemetry root"


def test_engagement_root_store_resolves_under_state(home):
    engagement._root_stores.pop(home, None)
    try:
        store = engagement._root_store(home)
        assert store.database_path == _migrated(home) / "metrics.sqlite3"
        assert store.outbox_directory == _migrated(home) / "outbox"
        # The constructor materialised them, so this is the path actually used, not just named.
        assert store.database_path.parent.is_dir() and store.outbox_directory.is_dir()
    finally:
        engagement._root_stores.pop(home, None)
    _assert_no_legacy_root(home)


def test_opted_out_process_purges_latches_under_state(home, monkeypatch):
    latch = _migrated(home) / ONBOARDING_LATCH_DIRNAME
    latch.mkdir(parents=True)
    (latch / "pending").write_text(TODAY, encoding="utf-8")
    monkeypatch.setattr(
        "hermes_cli.config.read_raw_config_readonly",
        lambda: {"telemetry": {"shared_metrics": {"enabled": False}}},
    )
    monkeypatch.setattr(process_metrics, "_STATE", {})

    process_metrics.begin_process("cli")

    assert not latch.exists(), "an opt-out must purge the latch at its contract path"
    _assert_no_legacy_root(home)


def test_update_claim_latch_resolves_under_state(home):
    update_id = "a" * 32

    first, latch = update_metrics._claim_update_id(update_id)

    assert first is True
    assert latch == _migrated(home) / update_metrics.RECORDED_DIRNAME / update_id
    assert latch.is_file()
    _assert_no_legacy_root(home)


def test_pending_updates_dir_resolves_under_state(home):
    assert update_metrics.pending_updates_dir(home) == _migrated(home) / update_metrics.PENDING_DIRNAME


def test_parked_update_receipt_lands_under_state(home):
    update_id = "b" * 32

    update_receipt._park_metric_receipt({"update_id": update_id, "outcome": "failed"}, True)

    parked = _migrated(home) / update_metrics.PENDING_DIRNAME / f"{update_id}.json"
    assert parked.is_file()
    _assert_no_legacy_root(home)
