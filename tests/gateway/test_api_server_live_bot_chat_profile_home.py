"""The peer DM hand-off resolves the OWNING PROFILE, not the store's directory.

``_admit_to_live_bot_chat`` derived the home it hands the live-Bot-Chat owner lookup and the
mailbox writer from ``<store>.parent``. On a migrated store that is the declared ``state``
CATEGORY directory, so every path those two take — the owner row's profile key, the mailbox
directory, the delivery record — resolved one level below the profile that owns the chat, and a
peer turn was never admitted to the Desktop holding it. The observable is the home the lookup is
asked about.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gateway.platforms.api_server import APIServerAdapter
from gateway.platforms.base import PlatformConfig


class _FakeDB:
    """Just the two members this admission path reads off the store."""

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
    """Drive the real admission with no live owner, and report the home the lookup received."""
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
    """A store belonging to no profile keeps its own root — that is what keeps an external copy
    beside the database it copies (``hermes sessions --db <other>``)."""
    store = tmp_path / "elsewhere" / "state.db"
    store.parent.mkdir(parents=True)
    home = await _home_the_owner_lookup_asked_about(adapter, monkeypatch, store)
    assert home == store.parent
