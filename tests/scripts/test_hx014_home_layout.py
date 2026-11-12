"""HX014: a relocatable home entry joined onto a home root reads the path the
layout moved. Narrow on purpose; the burn-down list may only shrink."""

from __future__ import annotations

import ast

import pytest

from scripts.code_health.config import RULES_BY_ID, _HOME_LAYOUT_BURN_DOWN, rule_applies
from scripts.code_health.py_rules import CHECKERS, Ctx, canonical_tree
from tests.scripts.test_code_health import REPO, _repo, _verdict


def _hits(src: str) -> list[int]:
    return sorted(set(CHECKERS["HX014"](canonical_tree(ast.parse(src)), Ctx())))


# --- shapes ---------------------------------------------------------------


@pytest.mark.parametrize("src", [
    'home / "state.db"\n',
    'get_hermes_home() / ".env"\n',
    'self._home / "auth.json"\n',
    'profile_dir / "gateway.lock"\n',
    'Path(home) / "state.db"\n',
    'PurePath(home) / "state.db"\n',
    'home_path / ".env"\n',
    'os.path.join(home, "state.db")\n',
    'Path(get_profile_dir(profile)) / "state.db"\n',
    'root / "telemetry"\n',
    'launch_home / ".env"\n',
    'new_dir / "honcho.json"\n',
    'source_root / "state.db"\n',
    # TD-17: the common spelling — a zero-argument normaliser between the resolver and the join.
    'get_hermes_home().resolve() / "state.db"\n',
    'get_hermes_home().expanduser() / ".env"\n',
    'get_hermes_home().absolute() / "auth.json"\n',
    'Path(get_hermes_home()).expandvars() / "state.db"\n',
    'hermes_root / ".env"\n',
    'target_root / ".env"\n',
])
def test_relocatable_join_shapes_are_flagged(src: str) -> None:
    assert _hits(src), src


@pytest.mark.parametrize("src", [
    'home / "state" / "state.db"\n',
    'home / "config.yaml"\n',
    'state_dir / "state.db"\n',
    'get_hermes_home_path("logs", category="logs") / "gateway.log"\n',
    'os.path.join("state", "state.db")\n',
    'os.path.join(home, "state", "state.db")\n',
    'Path(work) / "state.db"\n',
    'PurePath(work) / "state.db"\n',
    'Path(tmp) / "state.db"\n',
    'home / "notes.txt"\n',
    'home / f"{x}.db"\n',
    'get_hermes_home().resolve() / "state" / "state.db"\n',
    'Path(work).resolve() / "state.db"\n',
    'get_hermes_home().resolve().parent / "state.db"\n',
])
def test_non_relocatable_or_deep_joins_are_not_flagged(src: str) -> None:
    assert not _hits(src), src


@pytest.mark.parametrize("src", [
    'home / "cron" / "outbox"\n',
    'home / "cache" / "invented.json"\n',
    'os.path.join(home, "cache", "invented.json")\n',
    'get_hermes_deep_path("cron/outbox")\n',
    'get_hermes_home_path("logs", category="logs") / "invented.log"\n',
    'get_default_hermes_root() / "logs" / "invented.log"\n',
    # TD-17: the resolved spelling is the same question.
    'get_hermes_home().resolve() / "cron" / "invented.db"\n',
    'target_root / "memories" / "AGENTS.md"\n',
    'hermes_root / "cron" / "invented.json"\n',
])
def test_undeclared_second_level_names_are_flagged(src: str) -> None:
    """TD-13: a deep join is a defect when no table declares <category>/<segment>."""
    assert _hits(src), src


@pytest.mark.parametrize("src", [
    'home / "cron" / "output" / job_id\n',
    'home / "cache" / "banner_snapshot.json"\n',
    'home / "skills" / "my-skill" / "SKILL.md"\n',
    'os.path.join(home, "cron", "output")\n',
    'get_hermes_deep_path("cron/output")\n',
    # TD-17: the five names the review found, and the resolved spelling of a declared one.
    'get_hermes_home().resolve() / "cron" / "notepad.db"\n',
    'get_hermes_home().resolve() / "cron" / "deliveries.db"\n',
    'get_hermes_home().resolve() / "cron" / "suggestions.json"\n',
    'get_hermes_home().resolve() / "cron" / "bot_chat_pending"\n',
    'get_hermes_home().resolve() / "cron" / "executions.db"\n',
    'target_root / "memories" / "MEMORY.md"\n',
    'target_root / "memories" / "USER.md"\n',
])
def test_declared_second_level_names_pass(src: str) -> None:
    assert not _hits(src), src


# --- scope ---------------------------------------------------------------


@pytest.mark.parametrize("path, applies", [
    ("tests/x.py", False),
    ("tests/e2e/core/test_y.py", False),
    ("tests/conftest.py", False),
    ("plugins/foo/tests/test_z.py", False),
    ("scripts/release.py", False),
    ("hermes_constants.py", False),
    ("hermes_cli/main.py", True),        # its burn-down row was pruned as clean
    ("gateway/session_helpers.py", True),
])
def test_scope(path: str, applies: bool) -> None:
    assert rule_applies(RULES_BY_ID["HX014"], path) is applies


# --- fix text -------------------------------------------------------------


def test_fix_text_carries_the_d11_exception() -> None:
    """An agent that follows the fix text must not apply the generic resolver to the three
    names whose store ladder outranks it (D11): doing so splits reader from writer."""
    fix = RULES_BY_ID["HX014"].fix
    for needle in ("D11", "default_db_path_for", "auth_store_path_for", "_auth_file_path",
                   "default_env_path_for", "get_env_path"):
        assert needle in fix, f"HX014 fix text must name {needle}"


# --- burn-down list invariant -------------------------------------------


def test_burn_down_list_is_canonical() -> None:
    assert _HOME_LAYOUT_BURN_DOWN == tuple(sorted(set(_HOME_LAYOUT_BURN_DOWN)))


def test_burn_down_rows_still_have_a_real_site() -> None:
    for rel in _HOME_LAYOUT_BURN_DOWN:
        path = REPO / rel
        assert path.is_file(), f"burn-down row points at a missing file: {rel}"
        tree = canonical_tree(ast.parse(path.read_text(encoding="utf-8")))
        hits = list(CHECKERS["HX014"](tree, Ctx()))
        assert hits, f"{rel} is in the burn-down list but has no site; delete the row"


# --- wiring / verdict ----------------------------------------------------


def test_new_site_blocks(tmp_path, capsys) -> None:
    repo, base = _repo(tmp_path)
    code, out = _verdict(repo, base, {"pkg/new.py": "home = 1\np = home / \"state.db\"\n"}, capsys)
    assert code == 1, out
    assert "HX014" in out, out


def test_listed_file_is_silent(tmp_path, capsys) -> None:
    """A burn-down row waives the same shape in that file. With an EMPTY list there is no
    listed file to prove it on, and asserting the opposite would just duplicate
    ``test_new_site_blocks`` — TD-10 pruned the last row after fixing it."""
    if not _HOME_LAYOUT_BURN_DOWN:
        pytest.skip("the burn-down list is empty: no file is waived, so nothing to prove")
    repo, base = _repo(tmp_path)
    rel = _HOME_LAYOUT_BURN_DOWN[0]
    code, out = _verdict(repo, base, {rel: "home = 1\np = home / \"state.db\"\n"}, capsys)
    assert code == 0, out
