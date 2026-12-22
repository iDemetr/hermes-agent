"""HX014: a relocatable home entry joined onto a home root reads the path the layout moved."""

from __future__ import annotations

import ast

import pytest

from scripts.code_health.config import RULES_BY_ID, _HOME_LAYOUT_BURN_DOWN, rule_applies
from scripts.code_health.py_rules import CHECKERS, Ctx, canonical_tree
from tests.scripts.test_code_health import REPO, _repo, _verdict


def _hits(src: str) -> list[int]:
    return sorted(set(CHECKERS["HX014"](canonical_tree(ast.parse(src)), Ctx())))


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
    'get_hermes_home().resolve() / "state.db"\n',
    'get_hermes_home().expanduser() / ".env"\n',
    'get_hermes_home().absolute() / "auth.json"\n',
    'Path(get_hermes_home()).expandvars() / "state.db"\n',
    'hermes_root / ".env"\n',
    'target_root / ".env"\n',
    'target_home / "gateway.pid"\n',
    '_canonical_hermes_home(raw_home) / "gateway.pid"\n',
    '_get_hermes_home() / "state.db"\n',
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
    'get_hermes_home().resolve() / "cron" / "invented.db"\n',
    'target_root / "memories" / "AGENTS.md"\n',
    'hermes_root / "cron" / "invented.json"\n',
    '_get_hermes_home() / "cron" / "invented.jsonl"\n',
    '_hermes_home / "logs" / "invented.log"\n',
    'get_hermes_home() / "gateway" / "x.json"\n',
    'get_hermes_home() / "invented" / "x.json"\n',
    'os.path.join(get_hermes_home(), "invented", "x.json")\n',
])
def test_undeclared_second_level_names_are_flagged(src: str) -> None:
    assert _hits(src), src


@pytest.mark.parametrize("src", [
    'home / "cron" / "output" / job_id\n',
    'home / "cache" / "banner_snapshot.json"\n',
    'home / "skills" / "my-skill" / "SKILL.md"\n',
    'os.path.join(home, "cron", "output")\n',
    'get_hermes_home().resolve() / "cron" / "notepad.db"\n',
    'get_hermes_home().resolve() / "cron" / "deliveries.db"\n',
    'get_hermes_home().resolve() / "cron" / "suggestions.json"\n',
    'get_hermes_home().resolve() / "cron" / "bot_chat_pending"\n',
    'get_hermes_home().resolve() / "cron" / "executions.db"\n',
    'target_root / "memories" / "MEMORY.md"\n',
    'target_root / "memories" / "USER.md"\n',
    'home / "profiles" / "worker"\n',          # a declared DATA category, not an invented profile dir
    'home / "config.yaml" / "child"\n',        # a file name with a child is not a directory
])
def test_declared_second_level_names_pass(src: str) -> None:
    assert not _hits(src), src


@pytest.mark.parametrize("src", [
    'get_hermes_deep_path("cron/output")\n',            # subtree
    'get_hermes_path("cache/models")\n',                # subcategory
    'home / "cron/notepad.db"\n',                       # file
    'os.path.join(home, "cron/notepad.db")\n',
    'get_hermes_home_path("state/sticker_cache.json")\n',  # entry
    'get_hermes_deep_path("logs/update_receipts")\n',   # data-side entry
    'get_hermes_deep_path("kanban/boards")\n',          # data-side subtree
    'get_hermes_deep_path("cache/partials")\n',         # install-side subtree
])
def test_declared_level_two_literals_are_flagged(src: str) -> None:
    assert _hits(src), src


@pytest.mark.parametrize("src", [
    'name = "cron/notepad.db"\n',          # a declaration or a label is not a reader
    'open_db(path, db_label="cron/notepad.db")\n',
])
def test_bare_location_strings_are_not_flagged(src: str) -> None:
    assert not _hits(src), src


@pytest.mark.parametrize("src", [
    'get_hermes_path("invented")\n',
    'get_hermes_path("cron/output")\n',
    'get_hermes_path("models")\n',  # declared on two sides: ambiguous without side=
])
def test_unknown_entity_is_flagged(src: str) -> None:
    assert _hits(src), src


def test_declared_entity_passes_to_the_flat_resolver() -> None:
    assert not _hits('get_hermes_path("models", side="profile")\n')


@pytest.mark.parametrize("path, applies", [
    ("tests/x.py", False),
    ("tests/e2e/core/test_y.py", False),
    ("tests/conftest.py", False),
    ("plugins/foo/tests/test_z.py", False),
    ("scripts/release.py", False),
    ("hermes_constants.py", False),
    ("hermes_cli/main.py", True),
    ("gateway/session_helpers.py", True),
])
def test_scope(path: str, applies: bool) -> None:
    assert rule_applies(RULES_BY_ID["HX014"], path) is applies


def test_fix_text_carries_the_d11_exception() -> None:
    """Following the fix text must not apply the generic resolver to names whose store ladder outranks it (D11)."""
    fix = RULES_BY_ID["HX014"].fix
    for needle in ("D11", "default_db_path_for", "auth_store_path_for", "_auth_file_path",
                   "default_env_path_for", "get_env_path"):
        assert needle in fix, f"HX014 fix text must name {needle}"


def test_burn_down_list_is_canonical() -> None:
    assert _HOME_LAYOUT_BURN_DOWN == tuple(sorted(set(_HOME_LAYOUT_BURN_DOWN)))


def test_burn_down_rows_still_have_a_real_site() -> None:
    for rel in _HOME_LAYOUT_BURN_DOWN:
        path = REPO / rel
        assert path.is_file(), f"burn-down row points at a missing file: {rel}"
        tree = canonical_tree(ast.parse(path.read_text(encoding="utf-8")))
        hits = list(CHECKERS["HX014"](tree, Ctx()))
        assert hits, f"{rel} is in the burn-down list but has no site; delete the row"


def test_new_site_blocks(tmp_path, capsys) -> None:
    repo, base = _repo(tmp_path)
    code, out = _verdict(repo, base, {"pkg/new.py": "home = 1\np = home / \"state.db\"\n"}, capsys)
    assert code == 1, out
    assert "HX014" in out, out


def test_listed_file_is_silent(tmp_path, capsys) -> None:
    """A burn-down row waives the same shape in that file."""
    if not _HOME_LAYOUT_BURN_DOWN:
        pytest.skip("the burn-down list is empty: no file is waived, so nothing to prove")
    repo, base = _repo(tmp_path)
    rel = _HOME_LAYOUT_BURN_DOWN[0]
    code, out = _verdict(repo, base, {rel: "home = 1\np = home / \"state.db\"\n"}, capsys)
    assert code == 0, out
