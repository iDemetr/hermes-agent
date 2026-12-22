"""The tool-search livetest copies credentials from the resolved Hermes .env."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "evals" / "tool_search" / "tool_search_livetest.py"


def _load():
    spec = importlib.util.spec_from_file_location("tool_search_livetest", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_setup_copies_the_resolved_env(monkeypatch, tmp_path):
    from hermes_cli import env_loader

    real_home = tmp_path / "real-home"
    (real_home / "state").mkdir(parents=True)
    (real_home / ".env").write_text("OPENROUTER_API_KEY=root-key\n", encoding="utf-8")
    (real_home / "state" / ".env").write_text("OPENROUTER_API_KEY=state-key\n", encoding="utf-8")
    auth = tmp_path / "auth.json"
    auth.write_text("{}", encoding="utf-8")

    monkeypatch.setenv("HERMES_HOME", str(real_home))
    mod = _load()
    monkeypatch.setattr(mod, "ORIGINAL_AUTH", auth)
    monkeypatch.setattr(env_loader, "load_hermes_dotenv", lambda **kwargs: None)

    isolated = mod.setup_isolated_home(False)

    assert (isolated / ".env").read_text(encoding="utf-8") == "OPENROUTER_API_KEY=state-key\n"
