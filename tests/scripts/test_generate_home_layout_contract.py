"""scripts/generate_home_layout_contract.py -- the published contract is a view of the tables.

The point of the generator is that the committed markdown cannot drift from
``hermes_home_layout.py`` without a test going red, so these assert RELATIONSHIPS: the
rendering covers every name the tables declare, it covers the one rule whose violation
destroys data, it is reproducible byte for byte, importing it writes nothing, and
``--check`` is a working gate. None of them freeze a rendered value, so adding a category
or a placement is a one-line table edit and no test needs touching.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import hermes_home_layout as layout

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "generate_home_layout_contract.py"
COMMITTED = REPO_ROOT / "website" / "docs" / "user-guide" / "home-layout-contract.md"

_SIDES = (layout.PROFILE, layout.DATA)

# The heading whose section is the data-loss rule. The staleness coverage test looks the
# section up by this heading, so a renderer that renamed it would fail rather than quietly
# leave the ADJACENT discussion unfindable.
_ADJACENT_HEADING = "### Adjacent names: the one rule that loses data"


def _load():
    """Import the generator by path, the way the other scripts/ tests do."""
    spec = importlib.util.spec_from_file_location("generate_home_layout_contract", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _isolated_generator(tmp_path: Path, monkeypatch):
    """Point the generator at a tmp tree and drop the operator-side targets.

    Every test that calls ``write``/``check`` goes through here, so no test can reach the
    committed document or the operator's ``.agents`` copy.
    """
    module = _load()
    monkeypatch.setattr(module, "target_path", lambda: tmp_path / "home-layout-contract.md")
    monkeypatch.setattr(module, "EXTRA_TARGETS", {})
    return module


def test_render_contract_is_byte_identical_across_calls():
    """The staleness test compares the committed file against a fresh render.

    That comparison only means anything if rendering is a function of the tables alone, so
    this is the first assertion and it has no fixture: two calls, same bytes.
    """
    module = _load()

    assert module.render_contract().encode("utf-8") == module.render_contract().encode("utf-8")


def test_committed_contract_is_exactly_what_the_tables_render():
    """The staleness gate. Hand-editing the prose or changing a table without
    regenerating fails here; changing the table and re-running the generator is the
    supported way to change the document."""
    module = _load()

    assert COMMITTED.read_bytes() == module.render_contract().encode("utf-8"), (
        f"{COMMITTED.name} does not match what hermes_home_layout.py renders; "
        "run python scripts/generate_home_layout_contract.py"
    )


def test_render_mentions_every_declared_category_and_pinned_identity_file():
    """A table and its rendering are two views of one list, so the rendering cannot
    silently drop a row. A dropped category is a category a user is told does not exist;
    a dropped pinned file is one they move and lose the profile."""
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


def test_every_adjacent_derived_name_is_named_in_the_adjacent_discussion():
    """A ``category is None`` DerivedEntry is a SQLite sidecar, and moving one corrupts its
    database. This is the one rule in the document whose violation loses data, so a
    rendering that dropped it would be actively dangerous rather than merely incomplete."""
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
    """The tests below drive the generator in-process, and so does anything that imports
    it. An import-time write would rewrite the committed document during collection, with
    no way to notice.

    Only the committed repo file is snapshotted, by mtime as well as bytes: a rewrite of
    already-current content leaves the bytes identical, so mtime is what makes this more
    than a tautology. The operator-side targets under ``EXTRA_TARGETS`` need no snapshot —
    ``tests/home_io_guard.py`` refuses file I/O under the real Hermes home outright, so an
    import that touched one would fail the test session before it could pass silently.
    """
    module = _load()

    def snapshot():
        if not COMMITTED.exists():
            return None
        return COMMITTED.stat().st_mtime_ns, COMMITTED.read_bytes()

    before = snapshot()
    _load()
    assert snapshot() == before, "importing the generator changed the file it declares as an output"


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
    """``write`` reports whether it wrote, and that answer is the contract behind
    re-running the generator on a clean tree: a second run must not churn the file."""
    module = _isolated_generator(tmp_path, monkeypatch)

    assert module.write() is True
    assert module.write() is False, "a second write churned a file that already matched"
    assert module.check() == ()
