"""The reasoning-replay harness resolves credentials through the migrated home layout."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "evals" / "reasoning_replay" / "harness.py"


def _load(monkeypatch, home):
    monkeypatch.setenv("HERMES_HOME", str(home))
    spec = importlib.util.spec_from_file_location("reasoning_replay_harness", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_harness_reads_migrated_credential_stores(monkeypatch, tmp_path):
    home = tmp_path / ".hermes"
    (home / "state").mkdir(parents=True)
    (home / ".env").write_text("OPENAI_API_KEY=root-key\n", encoding="utf-8")
    (home / "state" / ".env").write_text("OPENAI_API_KEY=state-key\n", encoding="utf-8")
    (home / "auth.json").write_text(
        json.dumps({"providers": {"nous": {"agent_key": "root-agent"}}}), encoding="utf-8")
    (home / "state" / "auth.json").write_text(
        json.dumps({"providers": {"nous": {"agent_key": "state-agent"}}}), encoding="utf-8")

    mod = _load(monkeypatch, home)

    assert mod._dotenv()["OPENAI_API_KEY"] == "state-key"
    assert mod._nous_key() == "state-agent"
