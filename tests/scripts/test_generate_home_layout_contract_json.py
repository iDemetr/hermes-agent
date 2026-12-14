"""The JSON twin of the contract and the update_receipts placement the desktop reads through it."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import hermes_home_layout as layout
import hermes_home_layout_deep as deep

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "generate_home_layout_contract.py"
COMMITTED = REPO_ROOT / "apps" / "desktop" / "electron" / "home-layout.contract.json"


def _load():
    spec = importlib.util.spec_from_file_location("generate_home_layout_contract", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_json_covers_every_side_and_row():
    module = _load()
    payload = json.loads(module.render_json())

    assert set(payload["sides"]) == set(layout.sides())
    for side in layout.sides():
        view = payload["sides"][side]
        assert view["root_entries"] == layout.root_entries(side)
        assert [c["name"] for c in view["categories"]] == [
            category.name for category in layout.categories(side)
        ]
        assert [(e["base"], e["prefix"], e["suffix"], e["category"], e["replaces_suffix"], e["dot_prefixed"]) for e in view["derived"]] == [
            (e.base, e.prefix, e.suffix, e.category, e.replaces_suffix, e.dot_prefixed)
            for e in layout.derived_entries(side)
        ]
        assert [(s["name"], s["parent"], tuple(s["entries"])) for s in view["subcategories"]] == [
            (s.name, s.parent, s.entries) for s in deep.subcategories(side)
        ]


def test_json_is_byte_identical_across_calls():
    module = _load()
    assert module.render_json() == module.render_json()


def test_committed_json_matches_the_tables():
    """The artifact ships in the desktop build, so it must be the one the tables render."""
    module = _load()
    assert COMMITTED.read_bytes() == module.render_json().encode("utf-8")


def test_check_flags_a_stale_json(tmp_path, monkeypatch):
    module = _load()
    monkeypatch.setattr(module, "target_path", lambda: tmp_path / "home-layout-contract.md")
    monkeypatch.setattr(module, "json_target_path", lambda: tmp_path / "home-layout.contract.json")
    monkeypatch.setattr(module, "EXTRA_TARGETS", {})

    assert module.write() is True
    assert module.check() == ()

    (tmp_path / "home-layout.contract.json").write_text(
        json.dumps({"schema": 1, "sides": {}}), encoding="utf-8"
    )
    assert module.check() == (tmp_path / "home-layout.contract.json",)


def test_update_receipts_is_a_declared_data_row():
    """What the desktop's ``updateReceiptsDir`` and Python's ``receipts_dir`` both resolve."""
    assert layout.root_entries(layout.DATA)["update_receipts"] == "logs/update_receipts"
    assert layout.classify(layout.DATA, "update_receipts") == ("logs", "logs/update_receipts")
    assert "logs" in layout.category_names(layout.DATA)
