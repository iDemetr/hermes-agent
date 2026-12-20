"""The session-search eval runner reads the resolved Hermes .env for its API key."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "evals" / "session_search_schema" / "runner.py"


def _load(monkeypatch):
    spec = importlib.util.spec_from_file_location("session_search_runner", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_runner_reads_the_resolved_env(monkeypatch, tmp_path):
    home = tmp_path / ".hermes"
    (home / "state").mkdir(parents=True)
    (home / ".env").write_text("OPENROUTER_API_KEY=root-key\n", encoding="utf-8")
    (home / "state" / ".env").write_text("OPENROUTER_API_KEY=state-key\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    mod = _load(monkeypatch)

    assert mod._load_api_key() == "state-key"
    assert mod._env_path() == home / "state" / ".env"
