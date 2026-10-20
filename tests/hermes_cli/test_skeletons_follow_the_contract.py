"""The directory skeletons are projections of hermes_home_layout, not a second copy of it.

``ensure_hermes_home()`` scaffolds the active home and ``create_profile()`` scaffolds a
new one. Both used to carry their own hand-written tuple, and they had drifted: the
first named the legacy spellings ``pairing``/``image_cache``/``audio_cache`` that the
code reads only through ``get_hermes_dir()``'s fallback, and the second named a
different set again. A fresh home therefore materialised the layout the code had
already moved past, and no test compared the two lists, so the drift was invisible.

These assert how the two skeletons relate to the contract and to EACH OTHER. They
deliberately do not freeze a directory listing: the contract's tables grow with every
release, and a test pinning a fixed value would fail on every routine addition while
proving nothing about the relationship that matters.
"""

from hermes_cli import config
from hermes_cli.profiles import _PROFILE_DIRS

import hermes_home_layout as layout

_HERMES_HOME_SUBDIRS = config._HERMES_HOME_SUBDIRS

# The spellings the code moved past: ``get_hermes_dir("image_cache", "cache/images")``
# and friends read them through a legacy fallback, so a home that contains one is a
# home that has already re-materialised the pre-contract layout. ``pairing`` is the
# odd one out — the code writes ``platforms/pairing`` now.
_LEGACY_NAMES = frozenset({"image_cache", "audio_cache", "pairing"})

# Names ``_PROFILE_DIRS`` bootstraps that are NOT layout categories, each with a
# reader outside the layout's vocabulary. An undeclared name that is NOT in here is
# drift, and the contract's whole point is that a category nobody declared never
# reaches a fresh home:
#   home      — the back-compat/Docker HOME for tool subprocesses
#               (hermes_constants.get_subprocess_home()).
#   workspace — the user project tree the google_meet plugin keeps state under
#               ($HERMES_HOME/workspace/meetings/, plugins/google_meet/node/registry.py).
_PROFILE_EXTRAS = frozenset({"home", "workspace"})


def _categories(directories):
    """Top-level names in *directories* — the first segment of a ``a/b`` entry."""
    return {directory.split("/", 1)[0] for directory in directories}


def test_the_home_skeleton_is_the_contract_skeleton_plus_the_curator_log_dir():
    """``logs/curator`` is a subdirectory of the declared ``logs`` category, not a
    category of its own, so it is the one name the contract's skeleton cannot carry
    and the constant is the only correct place to declare it."""
    assert _HERMES_HOME_SUBDIRS == layout.skeleton_dirs(layout.PROFILE) + ("logs/curator",)


def test_the_home_skeleton_no_longer_carries_the_legacy_names():
    """Asserted directly, not only via the equality above: scaffolding ``image_cache``
    is the specific failure this change exists to stop, and an equality assertion
    hides which name came back if the contract itself ever drifts."""
    assert not set(_HERMES_HOME_SUBDIRS) & _LEGACY_NAMES


def test_the_profile_skeleton_bootstraps_nothing_the_contract_does_not_declare():
    """A fresh profile creates only declared categories, plus the two documented
    extras. Equality in BOTH directions: an undeclared name sneaking in and a
    documented one being dropped are the same class of bug, and the extras are
    readers, not categories — they are listed here so the check has somewhere to
    point instead of a blanket allowlist."""
    declared = set(layout.category_names(layout.PROFILE))
    extras = _categories(_PROFILE_DIRS) - declared
    assert extras == set(_PROFILE_EXTRAS), (
        f"profile skeleton bootstraps undeclared {sorted(extras)}, "
        f"expected only {sorted(_PROFILE_EXTRAS)}"
    )


def test_the_two_skeletons_agree_on_the_categories_they_share():
    """``ensure_hermes_home`` and ``create_profile`` both scaffold a profile-side home,
    so the names they have in common must be exactly the contract's skeleton — the two
    used to be ``hooks``/``pairing``/``image_cache`` against ``skins``/``plans``/
    ``workspace``, and a fresh home and a fresh profile disagreed about the very same
    directory.

    The subset half duplicates ``test_home_layout_contract`` on purpose: that drift was
    invisible precisely because nothing ever compared the two skeletons, and a test
    that only validates the contract module cannot see a caller that ignored it.
    """
    shared = set(_HERMES_HOME_SUBDIRS) & set(_PROFILE_DIRS)
    assert shared == set(layout.skeleton_dirs(layout.PROFILE)), (
        "the two skeletons no longer agree on the contract's profile skeleton: "
        f"{sorted(shared ^ set(layout.skeleton_dirs(layout.PROFILE)))}"
    )
    assert _categories(_PROFILE_DIRS) - _PROFILE_EXTRAS <= set(layout.category_names(layout.PROFILE))


def test_skins_is_scaffolded_by_both_skeletons():
    """``skins`` is a named regression, not an example: deriving these two skeletons from
    the contract silently dropped it, because ``skins`` was in the contract's CATEGORY
    table and in NEITHER its skeleton nor its lazy table — a category no code path made
    and no skeleton created. A fresh profile lost a user-facing directory with no error
    at all, so membership is asserted explicitly in both directions rather than left to
    whatever the partition happens to contain today.
    """
    assert "skins" in layout.skeleton_dirs(layout.PROFILE), "skins left the contract's profile skeleton"
    assert "skins" in _HERMES_HOME_SUBDIRS, "a fresh home no longer scaffolds skins/"
    assert "skins" in _PROFILE_DIRS, "a fresh profile no longer scaffolds skins/"


def test_a_fresh_home_is_scaffolded_without_the_legacy_names(tmp_path, monkeypatch):
    """The end-to-end proof, and the one a reviewer should be able to believe without
    reading any table above: point ``HERMES_HOME`` at a real directory, call the real
    ``ensure_hermes_home()``, and look at what landed on disk."""
    home = tmp_path / ".hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    # initialize_home() reads is_managed() off this module at call time; pin it so a
    # managed-mode developer box does not turn this into a permissions test.
    monkeypatch.setattr(config, "is_managed", lambda: False)
    config._HERMES_HOME_ENSURED.discard(str(home))

    config.ensure_hermes_home()

    for directory in _HERMES_HOME_SUBDIRS:
        assert (home / directory).is_dir(), f"{directory!r} was not scaffolded"
    for legacy in sorted(_LEGACY_NAMES):
        assert not (home / legacy).exists(), f"{legacy!r} was materialised by a fresh home"
