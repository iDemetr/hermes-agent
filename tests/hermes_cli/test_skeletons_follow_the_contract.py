"""The directory skeletons are projections of hermes_home_layout, not a second copy of it.

These assert how the two skeletons relate to the contract and to each other, not a frozen listing.
"""

from hermes_cli import config
from hermes_cli.profiles import _PROFILE_DIRS

import hermes_home_layout as layout

_HERMES_HOME_SUBDIRS = config._HERMES_HOME_SUBDIRS

_LEGACY_NAMES = frozenset({"image_cache", "audio_cache", "pairing"})

_PROFILE_EXTRAS = frozenset()


def _categories(directories):
    """Top-level names in *directories* — the first segment of a ``a/b`` entry."""
    return {directory.split("/", 1)[0] for directory in directories}


def test_the_home_skeleton_is_the_contract_skeleton_plus_the_curator_log_dir():
    """``logs/curator`` is a subdirectory of the declared ``logs`` category, not a category of its own."""
    assert _HERMES_HOME_SUBDIRS == layout.skeleton_dirs(layout.PROFILE) + ("logs/curator",)


def test_the_home_skeleton_no_longer_carries_the_legacy_names():
    """A returning legacy name is asserted directly, not only via the equality above."""
    assert not set(_HERMES_HOME_SUBDIRS) & _LEGACY_NAMES


def test_the_profile_skeleton_bootstraps_nothing_the_contract_does_not_declare():
    """A fresh profile creates only declared categories, plus the documented extras."""
    declared = set(layout.category_names(layout.PROFILE))
    extras = _categories(_PROFILE_DIRS) - declared
    assert extras == set(_PROFILE_EXTRAS), (
        f"profile skeleton bootstraps undeclared {sorted(extras)}, "
        f"expected only {sorted(_PROFILE_EXTRAS)}"
    )


def test_the_two_skeletons_agree_on_the_categories_they_share():
    """The names the two skeletons share must equal the contract's profile skeleton."""
    shared = set(_HERMES_HOME_SUBDIRS) & set(_PROFILE_DIRS)
    assert shared == set(layout.skeleton_dirs(layout.PROFILE)), (
        "the two skeletons no longer agree on the contract's profile skeleton: "
        f"{sorted(shared ^ set(layout.skeleton_dirs(layout.PROFILE)))}"
    )
    assert _categories(_PROFILE_DIRS) - _PROFILE_EXTRAS <= set(layout.category_names(layout.PROFILE))


def test_skins_is_scaffolded_by_both_skeletons():
    """``skins`` is a named regression and must be present in the contract and both skeletons."""
    assert "skins" in layout.skeleton_dirs(layout.PROFILE), "skins left the contract's profile skeleton"
    assert "skins" in _HERMES_HOME_SUBDIRS, "a fresh home no longer scaffolds skins/"
    assert "skins" in _PROFILE_DIRS, "a fresh profile no longer scaffolds skins/"


def test_a_fresh_home_is_scaffolded_without_the_legacy_names(tmp_path, monkeypatch):
    """End to end: a fresh home on disk carries the skeleton and none of the legacy names."""
    home = tmp_path / ".hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    # initialize_home() reads is_managed() at call time; pin it so managed mode does not make this a permissions test.
    monkeypatch.setattr(config, "is_managed", lambda: False)
    config._HERMES_HOME_ENSURED.discard(str(home))

    config.ensure_hermes_home()

    for directory in _HERMES_HOME_SUBDIRS:
        assert (home / directory).is_dir(), f"{directory!r} was not scaffolded"
    for legacy in sorted(_LEGACY_NAMES):
        assert not (home / legacy).exists(), f"{legacy!r} was materialised by a fresh home"
