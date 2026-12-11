"""The dashboard's named-profile action env must scrub what the DATA root's dotenv declares.

D11: ``.env`` has its own store ladder, so on a migrated root the keys live in ``state/.env``.
A ``Path(source_home) / ".env"`` join reads the pre-move file, finds no key, and lets the
dashboard profile's credential survive into ``hermes -p <other> ...``.
"""

from __future__ import annotations

import os
from pathlib import Path

# P16: importing the gateway/dashboard package at test time lets ``hermes_bootstrap`` probe
# ``<install>/manifest.json``, outside the IO guard's allowlist. Collection runs before the guard
# fixture installs, so pay that import here rather than inside the test.
import hermes_bootstrap


def test_action_env_scrubs_keys_declared_in_a_migrated_data_root_dotenv(tmp_path, monkeypatch):
    from hermes_cli import env_loader
    from hermes_cli.web_server_gateway import _profile_action_environment

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    root = tmp_path / ".hermes"
    profile = root / "profiles" / "work"
    profile.mkdir(parents=True)
    (profile / "config.yaml").write_text("{}\n", encoding="utf-8")  # identity marker
    (root / "state").mkdir()
    (root / "state" / ".env").write_text("DASHBOARD_ONLY_TOKEN=secret\n", encoding="utf-8")
    assert not (root / ".env").exists()
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setenv("DASHBOARD_ONLY_TOKEN", "secret")

    seen: list[Path] = []
    real = env_loader._env_keys_defined_in_dotenv
    monkeypatch.setattr(
        env_loader,
        "_env_keys_defined_in_dotenv",
        lambda path: (seen.append(Path(path)), real(path))[1],
    )
    # The scrub is the subject; building the real child env resolves the PM environment and, from
    # this checkout, probes ``<install>/manifest.json`` (P16). Keep the base plain.
    monkeypatch.setattr("tools.environments.local.build_subprocess_env", lambda base, **_: dict(base))

    action_env = _profile_action_environment(["-p", "work", "gateway", "stop"])

    assert root / "state" / ".env" in seen, f"read the root join instead: {seen}"
    assert "DASHBOARD_ONLY_TOKEN" not in action_env
    assert action_env["HERMES_HOME"] == str(profile)
    assert os.environ["DASHBOARD_ONLY_TOKEN"] == "secret"  # the parent process keeps its own
