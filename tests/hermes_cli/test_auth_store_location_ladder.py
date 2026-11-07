"""The auth store resolves new-first: ``state/auth.json`` when it is there, the root spelling
when it is not.

``auth.json`` relocates to ``state/`` per its ``PROFILE_ROOT_ENTRIES`` row; readers use the new->legacy ladder, root served until migration moves it. The reader
carries a transitional ladder instead, and these tests pin the three states a home can be in
while that is true:

* migrated (the ``state/`` copy exists) — read and written there;
* not migrated (only the root copy) — unchanged behaviour, which is the whole point of a
  fallback;
* fresh (neither copy) — the ROOT spelling, because a first login must produce the file identity
  detection looks for. Defaulting the other way would write a credential store no other reader
  can find.

``_global_auth_file_path()`` is asserted unchanged alongside: the data root's ``auth.json`` is a
different contract row (machine-wide store, its own ADJACENT ``auth.lock``), and this ladder does
not reach it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import hermes_cli.auth as auth


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home outside ``Path.home()/.hermes``, which is what ``_auth_file_path``'s seat belt
    refuses to touch under pytest."""
    root = tmp_path / "hermes-home"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    return root


def _write_store(path: Path, marker: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "providers": {"openrouter": {"api_key": marker}}}),
                    encoding="utf-8")
    return path


def test_relocated_store_is_resolved_when_it_exists(home):
    """The new spelling wins: a home a migration pass has already moved is served from ``state/``,
    and a store left at the root alongside it does not shadow the one the rest of the tree moved
    with it."""
    _write_store(home / "state" / "auth.json", "new")
    _write_store(home / "auth.json", "legacy")

    assert auth._auth_file_path() == home / "state" / "auth.json"
    assert auth._load_auth_store()["providers"]["openrouter"]["api_key"] == "new"


def test_a_home_that_has_not_migrated_keeps_serving_the_root_store(home):
    """The upgrade case. Falling back to the root spelling is what stops this ladder from
    logging every pre-migration user out."""
    _write_store(home / "auth.json", "legacy")

    assert auth._auth_file_path() == home / "auth.json"
    assert auth._load_auth_store()["providers"]["openrouter"]["api_key"] == "legacy"


def test_a_fresh_home_writes_the_identity_marker_spelling(home):
    """Neither copy exists, so the resolution must land on the ROOT spelling rather than on the
    destination: a first login that creates ``state/auth.json`` leaves profile liveness
    (``_PROFILE_IDENTITY_MARKERS``) and the ADJACENT ``auth.lock`` derivation looking at a file
    that was never written."""
    assert not (home / "state").exists()

    path = auth._auth_file_path()
    assert path == home / "auth.json"

    auth._save_auth_store({"providers": {"openrouter": {"api_key": "fresh"}}})
    assert json.loads((home / "auth.json").read_text(encoding="utf-8"))["providers"][
        "openrouter"]["api_key"] == "fresh"


def test_the_reader_hands_the_ladder_to_the_shared_helper(home, monkeypatch):
    """The ladder is data, not a second walk: ``_auth_file_path`` must hand the destination-first
    candidate order and the root fallback to ``hermes_constants.first_existing_home_entry``.

    Pinning the call (not the helper's internals) is what keeps this the only walk of the two
    spellings: a re-ordered constant or a dropped ``fallback`` shows up here as an argument change.
    """
    import hermes_constants

    seen = {}

    def recorder(candidates, *, accept=None, fallback):
        seen["candidates"] = list(candidates)
        seen["accept"] = accept
        seen["fallback"] = fallback
        return hermes_constants.first_existing_home_entry(
            candidates, accept=accept, fallback=fallback)

    monkeypatch.setattr(auth, "first_existing_home_entry", recorder)
    _write_store(home / "state" / "auth.json", "new")

    assert auth._auth_file_path() == home / "state" / "auth.json"
    assert seen["candidates"] == [home / "state" / "auth.json", home / "auth.json"]
    assert seen["fallback"] == home / "auth.json"
    assert seen["accept"] is Path.exists


def test_the_global_root_store_is_not_part_of_the_ladder(tmp_path, monkeypatch):
    """The data root's ``auth.json`` is its own contract row and keeps its own spelling: a
    profile-mode read-only fallback must not follow a relocation meant for the profile side, or a
    profile that has moved would start borrowing the machine-wide store."""
    data_root = tmp_path / "data-root"
    profile = data_root / "profiles" / "coder"
    profile.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(profile))
    _write_store(data_root / "auth.json", "global")
    _write_store(profile / "state" / "auth.json", "profile-side")

    assert auth._global_auth_file_path() == data_root / "auth.json"
    assert auth._auth_file_path() == profile / "state" / "auth.json"
    assert auth._load_global_auth_store()["providers"]["openrouter"]["api_key"] == "global"
    assert auth._load_auth_store()["providers"]["openrouter"]["api_key"] == "profile-side"
