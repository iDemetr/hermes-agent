"""HX015: a profile category joined by hand instead of resolved by name (TD-21).

The rule exists because HX014 cannot see a category at all: a category classifies to
``(name, name)``, so "destination differs from name" is false by construction. The list below
is the contract of the rule, and the burn-down list may only shrink (TD-24 owns the sweep).
"""

from __future__ import annotations

import ast

import pytest

from scripts.code_health.config import RULES_BY_ID, _CATEGORY_BURN_DOWN, rule_applies
from scripts.code_health.py_rules import CHECKERS, Ctx, canonical_tree
from tests.scripts.test_code_health import REPO, _repo, _verdict


def _hits(src: str) -> list[int]:
    return sorted(set(CHECKERS["HX015"](canonical_tree(ast.parse(src)), Ctx())))


# --- shapes ---------------------------------------------------------------


@pytest.mark.parametrize("src", [
    'home / "logs"\n',
    'get_hermes_home() / "skills"\n',
    'get_hermes_home().resolve() / "state"\n',
    'profile_dir / "cron"\n',
    'Path(home) / "cache"\n',
    'os.path.join(home, "sessions")\n',
    'self._home / "memories"\n',
    # A pair the table does not hold: the runtime raises, the rule reports it first.
    'get_hermes_dir("cache/imags", "image_cache")\n',
])
def test_category_join_shapes_are_flagged(src: str) -> None:
    assert _hits(src), src


@pytest.mark.parametrize("src", [
    # The resolver is the answer.
    'get_hermes_category_path("logs")\n',
    'get_hermes_subcategory_path("cache/models")\n',
    # Not a category: an identity file, a root entry, an unknown name.
    'home / "config.yaml"\n',
    'home / "telemetry"\n',
    'home / "notes.txt"\n',
    'home / f"{name}"\n',
    # Another side owns its own names: the rule is the PROFILE side's.
    'get_default_hermes_root() / "logs"\n',
    'data_root / "cache"\n',
    'install_root / "cache"\n',
    # A declared pair is the legacy rule working as designed.
    'get_hermes_dir("cache/images", "image_cache")\n',
    # A segment held in a variable is not statically answerable.
    'get_hermes_dir(new_subpath, old_name)\n',
])
def test_non_category_or_other_side_is_not_flagged(src: str) -> None:
    assert not _hits(src), src


# --- burn-down list invariant -------------------------------------------

def test_burn_down_list_is_canonical() -> None:
    assert _CATEGORY_BURN_DOWN == tuple(sorted(set(_CATEGORY_BURN_DOWN)))


def test_burn_down_rows_still_have_a_real_site() -> None:
    for rel in _CATEGORY_BURN_DOWN:
        path = REPO / rel
        assert path.is_file(), f"burn-down row points at a missing file: {rel}"
        tree = canonical_tree(ast.parse(path.read_text(encoding="utf-8")))
        hits = list(CHECKERS["HX015"](tree, Ctx()))
        assert hits, f"{rel} is in the burn-down list but has no site; delete the row"


# --- wiring / verdict ----------------------------------------------------

def test_new_site_blocks(tmp_path, capsys) -> None:
    repo, base = _repo(tmp_path)
    code, out = _verdict(repo, base, {"pkg/new.py": 'home = 1\np = home / "logs"\n'}, capsys)
    assert code == 1, out
    assert "HX015" in out, out


def test_listed_file_is_silent(tmp_path, capsys) -> None:
    """A burn-down row waives the same shape in that file. With an EMPTY list there is no
    listed file to prove it on, and asserting the opposite would just duplicate
    ``test_new_site_blocks`` — TD-24 pruned the last row after fixing it."""
    if not _CATEGORY_BURN_DOWN:
        pytest.skip("the burn-down list is empty: no file is waived, so nothing to prove")
    repo, base = _repo(tmp_path)
    rel = _CATEGORY_BURN_DOWN[0]
    code, out = _verdict(repo, base, {rel: 'home = 1\np = home / "logs"\n'}, capsys)
    assert code == 0, out


def test_rule_names_both_resolvers_and_the_table() -> None:
    fix = RULES_BY_ID["HX015"].fix
    for needle in ("get_hermes_category_path", "get_hermes_subcategory_path", "LEGACY_ALIASES"):
        assert needle in fix, f"HX015 fix text must name {needle}"
