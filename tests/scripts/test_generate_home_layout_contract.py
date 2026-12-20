"""scripts/generate_home_layout_contract.py -- the published contract is a view of the tables.

These assert relationships: coverage, reproducibility, no import-time writes, and a working --check gate.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import hermes_home_layout as layout
import hermes_home_layout_entities as entities

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "generate_home_layout_contract.py"

_SIDES = layout.sides()

# The staleness coverage test looks this section up by heading, so a rename must fail rather than silently drop it.
_ADJACENT_HEADING = "### Adjacent names: the one rule that loses data"


def _load():
    spec = importlib.util.spec_from_file_location("generate_home_layout_contract", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _isolated_generator(tmp_path: Path, monkeypatch):
    """Point the generator at a tmp tree, operator-side copy included."""
    module = _load()
    monkeypatch.setattr(module, "json_target_path", lambda: tmp_path / "home-layout.contract.json")
    monkeypatch.setattr(module, "sh_include_path", lambda: tmp_path / "home-layout.sh")
    monkeypatch.setattr(module, "ps1_include_path", lambda: tmp_path / "home-layout.ps1")
    monkeypatch.setattr(
        module, "EXTRA_TARGETS", {tmp_path / "home-layout-contract.md": module.render_contract}
    )
    return module


def test_render_contract_is_byte_identical_across_calls():
    """Rendering must be a function of the tables alone: two calls, same bytes."""
    module = _load()

    assert module.render_contract().encode("utf-8") == module.render_contract().encode("utf-8")


def test_render_publishes_every_entity_and_location() -> None:
    document = _load().render_contract()

    for side in _SIDES:
        for row in entities.placements(side):
            assert f"| `{row.entity}` | `{row.location}` |" in document, row
    assert _load().validation_problems() == ()


def test_json_publishes_the_same_entities() -> None:
    payload = json.loads(_load().render_json())

    for side in _SIDES:
        published = {row["entity"]: row["location"] for row in payload["sides"][side]["entities"]}
        assert published == {row.entity: row.location for row in entities.placements(side)}


def test_page_validation_rejects_a_missing_entity() -> None:
    document = _load().render_contract().replace("| `notepad.db` | `cron/notepad.db` | file |", "")

    problems = _load().validation_problems(document)

    assert any("notepad.db" in problem and "absent" in problem for problem in problems)


def test_committed_shell_includes_are_exactly_what_the_tables_render():
    """Committed shell includes must match what the tables render byte for byte."""
    module = _load()

    for path, render in (
        (module.sh_include_path(), module.render_sh_include),
        (module.ps1_include_path(), module.render_ps1_include),
    ):
        assert path.read_bytes() == render().encode("utf-8"), (
            f"{path.name} does not match what hermes_home_layout.py renders; "
            "run python scripts/generate_home_layout_contract.py"
        )


def test_the_shell_includes_are_check_guarded_targets():
    """``--check`` has to see them, or CI cannot notice a table edit that skipped the shell."""
    module = _load()
    targets = set(module._targets())

    assert {module.sh_include_path(), module.ps1_include_path()} <= targets, sorted(map(str, targets))


def test_render_mentions_every_declared_category_and_pinned_identity_file():
    """The rendering cannot silently drop a declared category or pinned identity file."""
    document = _load().render_contract()

    missing = [
        f"{side} {kind} {name!r}"
        for side in _SIDES
        for kind, names in (
            ("category", layout.category_names(side)),
            ("pinned identity file", layout.identity_files(side)),
        )
        for name in names
        if name not in document
    ]
    assert not missing, f"contract does not mention: {missing}"


def test_the_install_side_renders_without_claiming_the_root_is_user_data():
    """The rendered install side names no user data and names ``get_install_root_dir()`` as its resolver."""
    module = _load()
    document = module.render_contract()
    label = module._SIDE_LABELS[layout.INSTALL]

    assert label in document, "the install side has no heading, so its tables are unfindable"
    for name in layout.category_names(layout.INSTALL):
        assert name in document, f"install category {name!r} is missing from the contract"
    for name in layout.root_entries(layout.INSTALL):
        assert name in document, (
            f"install root entry {name!r} is missing from the contract, so a reader has no way "
            f"to learn it belongs at the install root rather than under state/"
        )
    assert "get_install_root_dir()" in document, (
        "the page must name the resolver that answers 'where is the install root', so there is "
        "one documented answer and it is not a second resolver spelled in prose"
    )

    summary = document.split(f"| {label} |", 1)[1].split("\n", 1)[0]
    assert "No user data" in summary, (
        f"the install side's summary does not say what it is NOT holding: {summary!r}"
    )
    assert "machine payload" in summary.lower()


def test_every_adjacent_derived_name_is_named_in_the_adjacent_discussion():
    """A ``category is None`` DerivedEntry is a SQLite sidecar, and moving one corrupts its database."""
    document = _load().render_contract()

    assert _ADJACENT_HEADING in document, "the ADJACENT discussion has no heading to find"
    section = document.split(_ADJACENT_HEADING, 1)[1].split("\n## ", 1)[0]
    adjacent = [
        entry
        for side in _SIDES
        for entry in layout.derived_entries(side)
        if entry.category is None
    ]
    assert adjacent, "no side declares an adjacent derived name, so the sidecar rule is unrenderable"
    for entry in adjacent:
        pattern = f"{entry.base}{entry.prefix}*{entry.suffix}"
        assert pattern in section, (
            f"adjacent derived name {pattern} is missing from the ADJACENT discussion; "
            f"{entry.base} loses its database if a sidecar is relocated"
        )


def test_importing_the_generator_writes_nothing():
    """Importing the generator must not rewrite any declared target, even with identical bytes."""
    module = _load()

    def snapshot():
        return {
            str(path): (path.stat().st_mtime_ns, path.read_bytes()) if path.exists() else None
            for path in module._targets()
        }

    before = snapshot()
    _load()
    assert snapshot() == before, "importing the generator changed a file it declares as an output"


def test_check_reports_would_rewrite_and_exits_non_zero(tmp_path, monkeypatch, capsys):
    module = _isolated_generator(tmp_path, monkeypatch)

    assert module.main(["--check"]) == 1
    assert "would rewrite" in capsys.readouterr().out
    assert not (tmp_path / "home-layout-contract.md").exists(), "--check wrote the file it was checking"


def test_check_exits_zero_against_an_up_to_date_tree(tmp_path, monkeypatch, capsys):
    module = _isolated_generator(tmp_path, monkeypatch)
    assert module.main([]) == 0
    capsys.readouterr()

    assert module.main(["--check"]) == 0
    assert "would rewrite" not in capsys.readouterr().out


def test_rewriting_an_up_to_date_target_writes_nothing(tmp_path, monkeypatch):
    """``write`` reports whether it wrote; a second run on a current tree must return False."""
    module = _isolated_generator(tmp_path, monkeypatch)

    assert module.write() is True
    assert module.write() is False, "a second write churned a file that already matched"
    assert module.check() == ()
