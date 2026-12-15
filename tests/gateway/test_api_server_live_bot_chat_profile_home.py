"""The peer DM hand-off resolves the OWNING PROFILE, not the store's directory.

``_admit_to_live_bot_chat`` must not derive the home from ``<store>.parent`` (``state`` on a
migrated store, one level below the profile) — the observable is the home the lookup is asked about.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gateway.platforms.api_server import APIServerAdapter
from gateway.platforms.base import PlatformConfig


class _FakeDB:
    def __init__(self, db_path):
        self.db_path = db_path

    def get_compression_tip(self, session_id):
        return session_id

    def close(self):
        pass


@pytest.fixture
def adapter():
    return APIServerAdapter(PlatformConfig(enabled=True))


async def _home_the_owner_lookup_asked_about(adapter, monkeypatch, store: Path):
    seen: list[Path] = []

    def _find(home):
        seen.append(home)
        return None  # no Desktop holds the chat, so the turn runs here

    monkeypatch.setattr("tools.bot_live_delivery.find_canonical_live_owner", _find)
    adapter._session_db = _FakeDB(store)
    assert await adapter._admit_to_live_bot_chat("bot-chat", "hello", None) is None
    assert seen, "the owner lookup was never asked, so this proves nothing"
    return seen[0]


@pytest.fixture
def migrated_profile_home(tmp_path):
    """A profile home in the migrated shape: the store is ``state/state.db``."""
    home = tmp_path / "profiles" / "creator"
    (home / "state").mkdir(parents=True)
    (home / "config.yaml").write_text("sessions:\n  show_subagents: true\n", encoding="utf-8")
    return home


@pytest.mark.asyncio
async def test_owner_lookup_gets_the_profile_of_a_migrated_store(adapter, monkeypatch,
                                                                 migrated_profile_home):
    home = await _home_the_owner_lookup_asked_about(
        adapter, monkeypatch, migrated_profile_home / "state" / "state.db")
    assert home == migrated_profile_home, (
        "the live-owner lookup and the mailbox writer were handed a category directory")


@pytest.mark.asyncio
async def test_owner_lookup_still_gets_the_home_of_an_unmigrated_store(adapter, monkeypatch,
                                                                       migrated_profile_home):
    home = await _home_the_owner_lookup_asked_about(
        adapter, monkeypatch, migrated_profile_home / "state.db")
    assert home == migrated_profile_home


@pytest.mark.asyncio
async def test_owner_lookup_gets_an_external_stores_own_root(adapter, monkeypatch, tmp_path):
    """A store belonging to no profile keeps its own root (external copy beside its database)."""
    store = tmp_path / "elsewhere" / "state.db"
    store.parent.mkdir(parents=True)
    home = await _home_the_owner_lookup_asked_about(adapter, monkeypatch, store)
    assert home == store.parent
