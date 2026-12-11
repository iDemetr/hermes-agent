"""Shared expectations for the home-layout relocation test files.

The cache, state/runtime and logs/backups relocation suites each pin the same
contract from a different category: every expectation is built from
``hermes_home_layout`` (``classify``), never from a literal path, so a contract
change that moved a destination would fail here instead of silently passing
against a stale spelling. This module holds the pieces that are literally the
same in those files; everything category-specific (reader tables, hazard
tests) stays in the file that owns it.
"""

from __future__ import annotations

from pathlib import Path

import hermes_home_layout as layout


def declared(side: str, name: str, categories: tuple[str, ...]) -> str:
    """The category-relative home the contract gives the home-root entry *name*."""
    resolved = layout.classify(side, name)
    assert resolved is not None and resolved[0] in categories, (
        f"{name!r} is not a {categories!r} entry; the expectation below would be vacuous"
    )
    return resolved[1]


def assert_reader_coverage(readers, relocated, readerless=frozenset()):
    """The reader list and the relocation list are the same list, both ways.

    A relocated entry with no reader is data moved out from under code still looking
    at the root; a reader for a name no pass relocates is a reader whose data silently
    stopped being found. *readerless* names the entries with no in-tree reader, each
    justified at its declaration site.
    """
    readers, relocated, readerless = set(readers), set(relocated), set(readerless)
    assert readers | readerless == relocated, (
        f"uncovered: {sorted(relocated - readers - readerless)}, "
        f"orphaned: {sorted(readers - relocated)}"
    )


def seed_populated_legacy(home: Path, name: str, *, as_dir: bool = False) -> Path:
    """A populated copy at the legacy root spelling of *name*; returns its path.

    The upgrade case every relocation suite pins: on a home no migration pass has
    reached, a populated legacy entry must still be served.
    """
    legacy = home / name
    legacy.parent.mkdir(parents=True, exist_ok=True)
    if as_dir:
        legacy.mkdir(exist_ok=True)
        (legacy / "carried-over").write_text("x", encoding="utf-8")
    else:
        legacy.write_text('{"carried": "over"}', encoding="utf-8")
    return legacy


def seed_two_spellings(
    home: Path, legacy_rel: str, declared_rel: str, *, legacy_text: str, declared_text: str
) -> tuple[Path, Path]:
    """Write DISAGREEING contents at both spellings; return ``(legacy, declared)``.

    A ladder reader that regressed to the legacy join must fail on the CONTENT it
    answers, not merely on the path: identical bytes at both spellings would pass
    either way.
    """
    legacy = home / legacy_rel
    declared = home / declared_rel
    for path, text in ((legacy, legacy_text), (declared, declared_text)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return legacy, declared


def make_profile_home(
    tmp_path: Path,
    monkeypatch,
    *,
    rel_parts: tuple[str, ...] = ("profile",),
    config_text: str = "telemetry: {}\n",
    delenv: tuple[str, ...] = (),
) -> Path:
    """A profile home the process actually resolves, with an identity marker on it."""
    root = tmp_path.joinpath(*rel_parts)
    root.mkdir(parents=True)
    (root / "config.yaml").write_text(config_text, encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(root))
    for var in delenv:
        # A machine that sets the var would otherwise send the expectation to a
        # path the home fixture never made.
        monkeypatch.delenv(var, raising=False)
    return root
