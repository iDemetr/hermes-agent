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
