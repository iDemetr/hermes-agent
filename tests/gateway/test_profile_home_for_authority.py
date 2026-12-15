"""Authority homes resolve through the layout contract, not store parent directories."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from gateway.session_authorities import authority_for_home, served_profile_name
from gateway.session_bot import _home
from gateway.session_contract import Principal


class FakeDB:
    def __init__(self, path: Path) -> None:
        self.db_path = str(path)


class FakeAuthority:
    def __init__(self, path: Path) -> None:
        self.profile_id = path.parent.parent.name
        self.db = FakeDB(path)


def _layout(tmp_path: Path) -> tuple[Path, FakeAuthority]:
    profile = tmp_path / "profiles" / "coder"
    state = profile / "state"
    state.mkdir(parents=True)
    store = state / "state.db"
    store.write_bytes(b"")
    return profile, FakeAuthority(store)


def test_bot_chat_home_is_profile_home_not_state_category(tmp_path):
    profile, authority = _layout(tmp_path)
    actor = Principal(
        subject="user",
        profile_id="coder",
        capabilities=frozenset({"session:submit"}),
        transport_id="test",
    )

    assert _home(authority, actor, "coder") == profile


def test_fallback_authority_lookup_requires_store_to_belong_to_profile(tmp_path):
    profile, authority = _layout(tmp_path)
    runner = SimpleNamespace(session_authorities=None, session_authority=authority)

    assert authority_for_home(runner, profile) is authority
    assert authority_for_home(runner, profile.parent) is None
