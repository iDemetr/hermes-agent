"""A stalled git or ruff probe must end as a legible error, not a silent hang."""

from __future__ import annotations

import subprocess

import pytest

from scripts.code_health import gitio, ruff_runner


class _TimeoutProc:
    pid = 4242

    def __init__(self):
        self.killed = False

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired(["git", "grep"], timeout)

    def kill(self):
        self.killed = True


def test_git_timeout_names_the_command_and_kills_the_group(tmp_path, monkeypatch):
    proc = _TimeoutProc()
    monkeypatch.setattr(gitio.subprocess, "Popen", lambda *args, **kwargs: proc)

    with pytest.raises(RuntimeError, match=r"git grep .* did not finish in 1s"):
        gitio.git(tmp_path, "grep", "HERMES", timeout=1)

    assert proc.killed is True


def test_version_probe_returns_none_fast_when_uvx_times_out(monkeypatch):
    seen = {}

    def stalled(*args, **kwargs):
        seen.update(kwargs)
        raise subprocess.TimeoutExpired(["uvx"], kwargs.get("timeout"))

    monkeypatch.setattr(ruff_runner.subprocess, "run", stalled)

    assert ruff_runner._version_of(["uvx", "ruff@0.15.10"]) is None
    assert seen["timeout"] <= 20
    assert seen["stdout"] is not subprocess.PIPE  # a fetch child cannot hold the pipe open
