"""Windows service self-heal for the default profile's moved layout.

Regression for the post-update state where the default profile lives at
``<root>/profiles/default`` but its Scheduled Task is still disabled under a
pre-move name (or points at the moved ``<root>/gateway-service`` launcher).
"""
import hashlib
import subprocess
import sys
import time
from pathlib import Path

import pytest


def _layout(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    root = tmp_path / ".hermes" / "current"
    home = root / "profiles" / "default"
    home.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(root))
    return root, home


def _launcher(home: Path) -> Path:
    from hermes_cli.gateway_windows import _build_gateway_vbs_script

    path = home / "gateway-service" / "Hermes_Gateway.vbs"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        _build_gateway_vbs_script(sys.executable, str(home), str(home), ""),
        encoding="utf-8", newline="",
    )
    return path


def _task_xml(name: str, launcher: Path, user: str, *, enabled: bool) -> str:
    from hermes_cli.gateway_windows import _build_scheduled_task_xml

    xml = _build_scheduled_task_xml(name, launcher, user)
    if not enabled:
        xml = xml.replace(
            "<Enabled>true</Enabled>\n    <Hidden>",
            "<Enabled>false</Enabled>\n    <Hidden>",
        )
    return xml


@pytest.mark.platforms("windows")
def test_default_profile_owns_bare_task_and_legacy_names(tmp_path, monkeypatch):
    from hermes_cli.gateway_runtime_service import _windows_task_names, service_suffix

    root, home = _layout(tmp_path, monkeypatch)

    assert service_suffix(home) == ""
    names = _windows_task_names(home)
    assert names[0] == "Hermes_Gateway"
    assert "Hermes_Gateway_default" in names
    assert "Hermes_Gateway_" + hashlib.sha256(str(root).encode()).hexdigest()[:8] in names


@pytest.mark.platforms("windows")
def test_named_profile_never_claims_the_default_task(tmp_path, monkeypatch):
    from hermes_cli.gateway_runtime_service import _windows_task_names

    root, _home = _layout(tmp_path, monkeypatch)
    worker = root / "profiles" / "worker"
    worker.mkdir()

    names = _windows_task_names(worker)
    assert names[0] == "Hermes_Gateway_worker"
    assert "Hermes_Gateway" not in names


@pytest.mark.platforms("windows")
def test_disabled_task_is_enabled_then_started(tmp_path, monkeypatch):
    from hermes_cli import gateway_runtime_service as service
    from hermes_cli import gateway_windows

    _root, home = _layout(tmp_path, monkeypatch)
    launcher = _launcher(home)
    user = r"PC\owner"
    name = "Hermes_Gateway"
    state = {"xml": _task_xml(name, launcher, user, enabled=False)}
    calls = []

    def fake_run(argv, deadline, *, encoding="utf-8"):
        calls.append(list(argv))
        if argv[0] == "whoami.exe":
            return subprocess.CompletedProcess(argv, 0, stdout=b'"PC\\owner","S-1-5-21-1"\r\n', stderr=b"")
        if argv[0] != "schtasks.exe":
            raise AssertionError(argv)
        if "/Query" in argv and "/FO" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout=f'"\\{name}","N/A","Ready"\r\n'.encode(), stderr=b"")
        if "/Query" in argv and "/XML" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout=state["xml"].encode("utf-16"), stderr=b"")
        if "/Change" in argv:
            assert "/ENABLE" in argv
            state["xml"] = state["xml"].replace("<Enabled>false</Enabled>", "<Enabled>true</Enabled>")
            return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")
        if "/Run" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")
        raise AssertionError(argv)

    monkeypatch.setattr(service, "_run", fake_run)
    monkeypatch.setattr(gateway_windows, "scheduled_task_drift", lambda _name, **_kw: [])
    monkeypatch.setattr(gateway_windows, "reconcile_scheduled_task", lambda *_a, **_k: pytest.fail("no repair needed"))

    found = service.discover_existing_gateway_service(home, deadline=time.monotonic() + 5)
    assert found is not None and found.backend == "windows"
    service.start_existing_gateway_service(found, deadline=time.monotonic() + 5)

    assert any("/Change" in call and "/ENABLE" in call for call in calls)
    assert sum("/Run" in call for call in calls) == 1


@pytest.mark.platforms("windows")
def test_legacy_disabled_task_with_missing_launcher_is_rebuilt(tmp_path, monkeypatch):
    from hermes_cli import gateway_runtime_service as service
    from hermes_cli import gateway_windows
    from hermes_cli.gateway_windows import _build_scheduled_task_xml

    root, home = _layout(tmp_path, monkeypatch)
    user = r"PC\owner"
    name = "Hermes_Gateway_" + hashlib.sha256(str(root).encode()).hexdigest()[:8]
    stale = root / "gateway-service" / f"{name}.vbs"
    state = {"xml": _task_xml(name, stale, user, enabled=False)}
    calls = []
    repaired = []

    def fake_run(argv, deadline, *, encoding="utf-8"):
        calls.append(list(argv))
        if argv[0] == "whoami.exe":
            return subprocess.CompletedProcess(argv, 0, stdout=b'"PC\\owner","S-1-5-21-1"\r\n', stderr=b"")
        assert argv[0] == "schtasks.exe"
        if "/Query" in argv and "/FO" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout=f'"\\{name}","N/A","Ready"\r\n'.encode(), stderr=b"")
        if "/Query" in argv and "/XML" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout=state["xml"].encode("utf-16"), stderr=b"")
        if "/Change" in argv:
            state["xml"] = state["xml"].replace("<Enabled>false</Enabled>", "<Enabled>true</Enabled>")
            return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")
        if "/Run" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")
        raise AssertionError(argv)

    def fake_reconcile(task_name, *, home=None, force=False, quiet=False):
        assert task_name == name
        assert force is True and quiet is True
        current = _launcher(home)
        state["xml"] = _build_scheduled_task_xml(task_name, current, user)
        repaired.append(task_name)
        return True

    monkeypatch.setattr(service, "_run", fake_run)
    monkeypatch.setattr(gateway_windows, "scheduled_task_drift", lambda _name, **_kw: [])
    monkeypatch.setattr(gateway_windows, "reconcile_scheduled_task", fake_reconcile)

    found = service.discover_existing_gateway_service(home, deadline=time.monotonic() + 5)
    assert found is not None and found.start_argv[-1] == name
    service.start_existing_gateway_service(found, deadline=time.monotonic() + 5)

    assert repaired == [name]
    assert any("/Change" in call and "/ENABLE" in call for call in calls)
    assert sum("/Run" in call for call in calls) == 1
    assert stale.exists() is False
