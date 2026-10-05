"""Invariant: a profile's OWN ``sessions:`` config governs its store's auto-archive.

``_maybe_auto_archive_for_profile`` sweeps an arbitrary profile's store, but the config it
read came from a zero-arg ``load_config()`` — i.e. the PROCESS HERMES_HOME. On a host serving
several profiles, the launch profile's ``auto_archive`` / ``auto_archive_days`` silently
decided every other profile's retention.

Real stores, real ``config.yaml`` files and the real ``_check_gateway_running`` predicate;
only the profile -> home mapping is redirected at temp dirs.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hermes_cli import web_server_sessions as wss


def _write_config(home: Path, *, auto_archive_days: int) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text(
        "sessions:\n"
        "  auto_archive: true\n"
        f"  auto_archive_days: {auto_archive_days}\n"
        "  min_interval_hours: 0\n",
        encoding="utf-8",
    )


@pytest.fixture
def two_profile_homes(tmp_path, monkeypatch):
    """Launch profile 'a' never archives; served profile 'b' archives immediately."""
    from hermes_state import SessionDB

    home_a, home_b = tmp_path / "a", tmp_path / "b"
    _write_config(home_a, auto_archive_days=3650)
    _write_config(home_b, auto_archive_days=0)

    db = SessionDB(db_path=home_b / "state.db")
    db.create_session("s1", "cli")
    db.append_message("s1", "user", "hello")
    db.close()

    # Process home is the LAUNCH profile's.
    monkeypatch.setenv("HERMES_HOME", str(home_a))
    monkeypatch.setattr(
        wss, "_session_db_path_for_profile",
        lambda profile: (home_b if profile == "b" else home_a) / "state.db")
    monkeypatch.setattr(wss, "_last_auto_archive_check", {})
    return home_b


def _archived(db_path: Path) -> bool:
    from hermes_state import SessionDB

    db = SessionDB(db_path=db_path)
    try:
        return bool((db.get_session("s1") or {}).get("archived"))
    finally:
        db.close()


def test_auto_archive_uses_the_swept_profiles_own_retention_config(two_profile_homes):
    home_b = two_profile_homes

    wss._maybe_auto_archive_for_profile("b")

    assert _archived(home_b / "state.db"), (
        "profile b's store was swept with another profile's sessions.auto_archive_days")


def test_auto_archive_reads_the_profile_config_of_a_migrated_store(tmp_path, monkeypatch):
    """A migrated store (``<profile>/state/state.db``) is swept with the profile's own retention.

    The home was resolved as ``<store>.parent``, which on a migrated profile is the declared
    ``state`` CATEGORY: no ``config.yaml`` there, so ``load_config()`` returned ``DEFAULT_CONFIG``'s
    ``auto_archive: false`` and this profile's stale sessions were never archived at all. The
    launch profile carries the opposite setting to prove the read is the swept profile's, not the
    process's.
    """
    from hermes_state import SessionDB

    launch, served = tmp_path / "launch", tmp_path / "served"
    _write_config(served, auto_archive_days=0)
    # Launch profile: auto_archive explicitly OFF, so a process-home read would skip the sweep.
    launch.mkdir(parents=True)
    (launch / "config.yaml").write_text("sessions:\n  auto_archive: false\n", encoding="utf-8")

    store = served / "state" / "state.db"
    store.parent.mkdir(parents=True)
    db = SessionDB(db_path=store)
    db.create_session("s1", "cli")
    # Stale, without a message: age is what the sweep reads, and appending one would drag the
    # agent import graph in behind it.
    db._conn.execute(
        "UPDATE sessions SET started_at = 1, last_activity_at = 1 WHERE id = ?", ("s1",))
    db._conn.commit()
    db.close()

    monkeypatch.setenv("HERMES_HOME", str(launch))
    monkeypatch.setattr(wss, "_session_db_path_for_profile", lambda profile: store)
    monkeypatch.setattr(wss, "_last_auto_archive_check", {})

    wss._maybe_auto_archive_for_profile("served")

    assert _archived(store), (
        "a migrated profile's store was swept with a config read one level too deep, "
        "so auto_archive never turned on for it")
