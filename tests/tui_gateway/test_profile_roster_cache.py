"""A degraded session read must not be memoised.

The Bots roster re-reads every profile each 5s and reuses the answer while that profile's store
has not moved. An idle store's signature does not change, so memoising a FAILED open pinned the
blank result: the profile's chats stayed invisible for the life of the process even though the
database was healthy, because the one moment it would not open — the migration swapping the file
underneath — had long since passed.
"""
from tui_gateway import profile_roster_cache as cache_mod


def test_failed_read_is_not_memoised(tmp_path, monkeypatch):
    profile = tmp_path / "creator"
    db = profile / "state" / "state.db"
    db.parent.mkdir(parents=True)
    db.write_bytes(b"")

    monkeypatch.setattr(cache_mod, "_SESSION_CACHE", {})

    good = {"last_session": {"id": "s1"}}
    calls: list[int] = []

    def compute():
        calls.append(1)
        # First poll: the store is there but will not open. Second: it does.
        return good if len(calls) > 1 else None

    assert cache_mod.cached_session_fields(profile, compute) is None
    assert cache_mod.cached_session_fields(profile, compute) == good
