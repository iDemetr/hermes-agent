"""A degraded session read must not be memoised.

The Bots roster reuses a profile's answer while its store signature is unchanged, pinning a failed open."""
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
        return good if len(calls) > 1 else None

    assert cache_mod.cached_session_fields(profile, compute) is None
    assert cache_mod.cached_session_fields(profile, compute) == good
