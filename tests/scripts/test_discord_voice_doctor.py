"""The Discord voice doctor loads the Hermes .env the contract resolves for the profile."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "discord-voice-doctor.py"


def _load_doctor(monkeypatch, home):
    monkeypatch.setenv("HERMES_HOME", str(home))
    spec = importlib.util.spec_from_file_location("discord_voice_doctor", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_doctor_reads_the_relocated_dotenv(monkeypatch, tmp_path):
    from hermes_cli import env_loader

    home = tmp_path / ".hermes"
    (home / "state").mkdir(parents=True)
    (home / ".env").write_text("DISCORD_BOT_TOKEN=root-token\n", encoding="utf-8")
    (home / "state" / ".env").write_text("DISCORD_BOT_TOKEN=state-token\n", encoding="utf-8")
    for name in ("DISCORD_BOT_TOKEN", "DISCORD_ALLOWED_USERS", "GROQ_API_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    def loader(*, hermes_home, **kwargs):
        env_path = Path(hermes_home) / ".env"
        if env_path.is_file():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.startswith("#"):
                    key, value = line.split("=", 1)
                    monkeypatch.setenv(key.strip(), value.strip())

    monkeypatch.setattr(env_loader, "load_hermes_dotenv", loader)
    mod = _load_doctor(monkeypatch, home)
    monkeypatch.setattr(mod, "section", lambda title: None)
    monkeypatch.setattr(mod, "check", lambda *args, **kwargs: None)
    monkeypatch.setattr(mod, "warn", lambda *args, **kwargs: None)

    ok, token, _, _ = mod.check_env_vars()

    assert ok is True
    assert token == "state-token"
