"""The layout migration may not lose a secret, a database or user content.

These are the regression tests for the protected pass: the rules that decide
whether two paths may meet at all, before any merge happens. They exist
because the merge rules alone were not enough -- a newer comment-only ``.env``
replaced a real one, and a non-empty ``state-snapshots/`` was deleted because
``backups/`` already existed.

Each test names the failure it prevents, and each one asserts on the FILES,
not only on the report: a refusal that still moved the data would leave the
report looking right and the home looking wrong.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import hermes_home_layout as layout
import hermes_home_layout_safety as safety
from hermes_cli.layout_migration import migrate_category_root, migrate_profile_home


def _write(path: Path, text: str, *, age_seconds: float = 0.0) -> Path:
    """Write *path* with a modification time *age_seconds* in the past."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    when = time.time() - age_seconds
    os.utime(path, (when, when))
    return path


def _bytes(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def test_classification_reads_the_class_off_the_contract(tmp_path):
    home = tmp_path
    (home / "state").mkdir()
    (home / "cache" / "models").mkdir(parents=True)
    (home / "state-snapshots").mkdir()
    (home / "cache" / "models" / "models_dev.json").write_text("{}", encoding="utf-8")

    assert safety.classify(home, layout.PROFILE, home / ".env") == safety.SECRETS
    assert safety.classify(home, layout.PROFILE, home / "auth.json") == safety.SECRETS
    assert (
        safety.classify(home, layout.PROFILE, home / "slack_tokens.json") == safety.SECRETS
    )
    assert safety.classify(home, layout.PROFILE, home / "config.yaml") == safety.CONFIG
    assert safety.classify(home, layout.PROFILE, home / "state.db") == safety.DB_UNIT
    assert safety.classify(home, layout.PROFILE, home / "gateway.pid") == safety.LOCK
    assert (
        safety.classify(home, layout.PROFILE, home / "gateway_state.json") == safety.LOCK
    )
    # A directory is user content unless the contract declares its category
    # regenerable, and the decision is read from the category, not from a list
    # of names this module keeps.
    assert (
        safety.classify(home, layout.PROFILE, home / "state-snapshots") == safety.USER_DIR
    )
    assert safety.classify(home, layout.PROFILE, home / "cache") == safety.REGENERABLE
    assert (
        safety.classify(home, layout.PROFILE, home / "cache" / "models") == safety.REGENERABLE
    )
    assert (
        safety.classify(home, layout.PROFILE, home / "state" / "channel.json")
        == safety.STATE_JSON
    )


def test_an_unclassified_path_is_unknown(tmp_path):
    """A path no rule covers is UNKNOWN, and UNKNOWN blocks."""
    home = tmp_path
    _write(home / "local-patches.stamp", "1")

    assert safety.classify(home, layout.PROFILE, home / "local-patches.stamp") == safety.UNKNOWN


# ---------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------


def test_a_newer_env_stub_never_replaces_a_real_env(tmp_path):
    home = tmp_path
    _write(home / ".env", "# nothing but a comment\n", age_seconds=0)
    _write(home / "state" / ".env", "API_KEY=real\n", age_seconds=3600)

    report = migrate_category_root(home, category="state", side=layout.PROFILE)

    assert (home / "state" / ".env").read_text(encoding="utf-8") == "API_KEY=real\n"
    # The source is left for the guard to quarantine, never deleted here.
    assert (home / ".env").exists()
    assert report.blocked, report.conflicts
    assert any("stub-source" in line for line in report.conflicts)


def test_two_real_env_files_are_never_merged(tmp_path):
    home = tmp_path
    _write(home / ".env", "API_KEY=one\n", age_seconds=0)
    _write(home / "state" / ".env", "API_KEY=two\n", age_seconds=3600)

    report = migrate_category_root(home, category="state", side=layout.PROFILE)

    assert (home / ".env").read_text(encoding="utf-8") == "API_KEY=one\n"
    assert (home / "state" / ".env").read_text(encoding="utf-8") == "API_KEY=two\n"
    assert any("real-real" in line for line in report.conflicts)


def test_an_identical_env_is_dropped_only_after_the_hash(tmp_path):
    home = tmp_path
    _write(home / ".env", "API_KEY=same\n", age_seconds=0)
    _write(home / "state" / ".env", "API_KEY=same\n", age_seconds=3600)

    report = migrate_category_root(home, category="state", side=layout.PROFILE)

    assert not (home / ".env").exists()
    assert (home / "state" / ".env").read_text(encoding="utf-8") == "API_KEY=same\n"
    assert not report.conflicts, report.conflicts


# ---------------------------------------------------------------------------
# Databases
# ---------------------------------------------------------------------------


def test_a_database_base_is_never_replaced_while_a_destination_wal_exists(tmp_path):
    home = tmp_path
    _bytes(home / "state.db", b"NEW-BASE")
    _bytes(home / "state" / "state.db", b"OLD-BASE")
    _bytes(home / "state" / "state.db-wal", b"LIVE-WAL")

    report = migrate_category_root(home, category="state", side=layout.PROFILE)

    assert (home / "state.db").read_bytes() == b"NEW-BASE"
    assert (home / "state" / "state.db").read_bytes() == b"OLD-BASE"
    assert (home / "state" / "state.db-wal").read_bytes() == b"LIVE-WAL"
    assert any("database-unit-differs" in line for line in report.conflicts)


def test_a_database_unit_moves_whole_when_the_destination_is_absent(tmp_path):
    home = tmp_path
    _bytes(home / "state.db", b"BASE")
    _bytes(home / "state.db-wal", b"WAL")

    report = migrate_category_root(home, category="state", side=layout.PROFILE)

    assert (home / "state" / "state.db").read_bytes() == b"BASE"
    assert (home / "state" / "state.db-wal").read_bytes() == b"WAL"
    assert not (home / "state.db").exists()
    assert not report.conflicts, report.conflicts


def test_the_database_unit_verdict_compares_the_whole_unit(tmp_path):
    home = tmp_path
    _bytes(home / "state.db", b"BASE")
    _bytes(home / "state" / "state.db", b"BASE")
    _bytes(home / "state" / "state.db-wal", b"WAL")

    decision = safety.decide_database_unit(home / "state.db", home / "state" / "state.db")

    assert decision.blocked
    assert decision.reason == safety.R_DATABASE_UNIT


# ---------------------------------------------------------------------------
# Directories
# ---------------------------------------------------------------------------


def test_a_non_empty_user_directory_is_never_deleted_by_a_unit_merge(tmp_path):
    home = tmp_path
    _write(home / "state-snapshots" / "snapshot.txt", "a snapshot")
    _write(home / "backups" / "something-else.txt", "another file")

    report = migrate_category_root(home, category="backups", side=layout.PROFILE)

    assert (home / "state-snapshots" / "snapshot.txt").read_text(encoding="utf-8") == "a snapshot"
    assert (home / "backups" / "something-else.txt").exists()
    assert report.blocked, report.conflicts


def test_an_identical_directory_manifest_is_dropped_after_verification(tmp_path):
    home = tmp_path
    # ``state-snapshots`` relocates into the ``backups`` CATEGORY, so the two
    # trees that are compared are the source directory and the category
    # directory itself.
    _write(home / "state-snapshots" / "snapshot.txt", "same bytes")
    _write(home / "backups" / "snapshot.txt", "same bytes")

    report = migrate_category_root(home, category="backups", side=layout.PROFILE)

    assert not (home / "state-snapshots").exists()
    assert (home / "backups" / "snapshot.txt").read_text(encoding="utf-8") == "same bytes"
    assert not report.conflicts, report.conflicts


def test_an_unknown_collision_is_reported_and_left_untouched(tmp_path):
    home = tmp_path
    _write(home / "local-patches.stamp", "new", age_seconds=0)
    _write(home / "state" / "local-patches.stamp", "old", age_seconds=3600)

    report = migrate_category_root(home, category="state", side=layout.PROFILE)

    assert (home / "local-patches.stamp").read_text(encoding="utf-8") == "new"
    assert (home / "state" / "local-patches.stamp").read_text(encoding="utf-8") == "old"
    assert report.blocked, report.conflicts


# ---------------------------------------------------------------------------
# Locks and regenerable paths
# ---------------------------------------------------------------------------


def test_a_lock_collision_is_destination_wins_and_never_a_date_merge(tmp_path):
    home = tmp_path
    _write(home / "gateway.pid", "999", age_seconds=0)
    _write(home / "runtime" / "gateway.pid", "111", age_seconds=3600)

    report = migrate_category_root(home, category="runtime", side=layout.PROFILE)

    assert (home / "runtime" / "gateway.pid").read_text(encoding="utf-8") == "111"
    assert not (home / "gateway.pid").exists()
    assert not report.conflicts, report.conflicts


def test_a_regenerable_catalog_still_merges_by_date(tmp_path):
    home = tmp_path
    _write(home / "models_dev_cache.json", "new", age_seconds=0)
    _write(home / "cache" / "models" / "models_dev.json", "old", age_seconds=3600)

    report = migrate_category_root(home, category="cache", side=layout.PROFILE)

    assert (home / "cache" / "models" / "models_dev.json").read_text(encoding="utf-8") == "new"
    assert not report.blocked, report.conflicts


# ---------------------------------------------------------------------------
# The journal
# ---------------------------------------------------------------------------


def test_a_refusal_is_journalled_without_the_secret_it_is_about(tmp_path):
    home = tmp_path
    _write(home / ".env", "# comment only\n", age_seconds=0)
    _write(home / "state" / ".env", "API_KEY=supersecretvalue\n", age_seconds=3600)

    migrate_profile_home(home)

    journal = home / "logs" / safety.CONFLICT_JOURNAL_NAME
    assert journal.exists()
    text = journal.read_text(encoding="utf-8")
    assert "supersecretvalue" not in text
    assert "protected" in text
    payload = json.loads(text)
    assert payload["conflicts"]


def test_a_home_without_refusals_gets_no_journal(tmp_path):
    home = tmp_path
    (home / "state").mkdir()

    migrate_profile_home(home)

    assert not (home / "logs" / safety.CONFLICT_JOURNAL_NAME).exists()


# ---------------------------------------------------------------------------
# The stub detector
# ---------------------------------------------------------------------------


def test_stub_detection_covers_the_shapes_policy_v1_names(tmp_path):
    home = tmp_path
    _write(home / "empty.env", "")
    _write(home / "comment.env", "# nothing\n")
    _write(home / "real.env", "KEY=value\n")
    _write(home / "empty.json", "{}")
    _write(home / "real.json", '{"a": 1}')
    (home / "empty-dir").mkdir()

    assert safety.is_stub(home / "empty.env")
    assert safety.is_stub(home / "comment.env")
    assert not safety.is_stub(home / "real.env")
    assert safety.is_stub(home / "empty.json")
    assert not safety.is_stub(home / "real.json")
    assert safety.is_stub(home / "empty-dir")
