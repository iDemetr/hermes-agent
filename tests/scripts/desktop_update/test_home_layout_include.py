"""The generated shell includes: one spelling per language, and a loud absence.

TD-11. The two desktop-update shims read the receipt store's place — and the
``<root>/profiles/<name>`` → ``<root>`` rule — from an include generated beside them and
committed in the same commit. Two things have to hold, and they pull in opposite directions:

* the include must say what the tables say (otherwise it is the sixth hand-written copy),
* and it must never be *absent* mid-update, because the shim runs while an update is in
  flight and a ``source`` of a missing file is the one failure that cannot degrade.

The committed files are generated DATA (like ``home-layout.contract.json``), so reading them
is reading an artefact, not the shape of an implementation. The behaviour is exercised by
running the real PowerShell functions and the real shim.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SHIM_DIR = REPO / "scripts" / "desktop-update"
CONTRACT = REPO / "apps" / "desktop" / "electron" / "home-layout.contract.json"


def _declared_receipt_store() -> str:
    """The DATA-side row the Python tables render, read from the published contract."""
    payload = json.loads(CONTRACT.read_text(encoding="utf-8"))
    return payload["sides"]["data"]["root_entries"]["update_receipts"]


def test_both_includes_carry_the_receipt_store_the_contract_declares():
    """Two languages, one value: a table edit that reaches only one of them fails here."""
    store = _declared_receipt_store()
    sh = (SHIM_DIR / "home-layout.sh").read_text(encoding="utf-8")
    ps1 = (SHIM_DIR / "home-layout.ps1").read_text(encoding="utf-8")

    assert f"HERMES_CONTRACT_UPDATE_RECEIPTS_REL='{store}'" in sh, sh
    assert f"$HermesContractUpdateReceiptsRel = '{store}'" in ps1, ps1


@pytest.mark.platforms("windows")
def test_the_powershell_include_maps_a_profile_home_to_its_data_root(tmp_path: Path) -> None:
    """The rule the deleted inline normalisation provided, exercised on the real function."""
    probe = tmp_path / "probe.ps1"
    probe.write_text(
        "param([string]$Include, [string]$DataRoot)\n"
        ". $Include\n"
        "Write-Output $HermesContractUpdateReceiptsRel\n"
        "Write-Output (Get-HermesContractDataRoot (Join-Path $DataRoot 'profiles\\alice'))\n"
        "Write-Output (Get-HermesContractDataRoot $DataRoot)\n",
        encoding="ascii",
    )
    data_root = tmp_path / "hermes"
    data_root.mkdir()

    completed = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(probe),
         "-Include", str(SHIM_DIR / "home-layout.ps1"), "-DataRoot", str(data_root)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    assert lines == [_declared_receipt_store(), str(data_root), str(data_root)], completed.stdout


FAKE_HERMES = """#!/usr/bin/env bash
case "$*" in *--help*) echo "--keep-stash"; exit 0 ;; esac
if [ "$1" = update ]; then
  d="$HERMES_TEST_DATA/logs/update_receipts"
  mkdir -p "$d"
  printf '{\\n  "correlation_id": "%s",\\n  "outcome": "interrupted",\\n  "finished_at": "2026-11-11T12:00:00+00:00"\\n}\\n' \\
    "${HERMES_UPDATE_CORRELATION_ID:-}" > "$d/latest.json"
  exit 130
fi
exit 0
"""


@pytest.mark.platforms("posix")
@pytest.mark.skipif(not os.path.exists("/bin/bash"), reason="posix.sh runs under /bin/bash")
def test_the_posix_shim_reads_a_profile_homes_receipt_from_the_data_root(tmp_path: Path) -> None:
    """The other half of the same rule, through the real shim.

    HERMES_HOME is a profile home and the receipt sits at the DATA root: the hand-off must
    call that a committed update (exit 130 after the commit point) rather than a failed one.
    With the receipt under the profile home instead, the same run reports a failure — which is
    what makes this an assertion about the rule and not about the fixture.
    """
    data_root = tmp_path / "hermes"
    profile_home = data_root / "profiles" / "alice"
    profile_home.mkdir(parents=True)
    install_root = tmp_path / "install" / "hermes-agent"
    launcher = install_root / "venv" / "bin" / "hermes"
    launcher.parent.mkdir(parents=True)
    launcher.write_text(FAKE_HERMES)
    launcher.chmod(0o755)

    subprocess.run(
        ["/bin/bash", str(SHIM_DIR / "posix.sh"), "--install-root", str(install_root),
         "--no-ui", "--desktop-pid", "0"],
        env={**os.environ, "HERMES_HOME": str(profile_home), "TMPDIR": str(tmp_path),
             "HERMES_RUNTIME_DIR": str(tmp_path / "empty-store"), "HERMES_TEST_DATA": str(data_root)},
        timeout=180, check=True, capture_output=True, text=True,
    )

    result_path = profile_home / ".hermes-update-result.json"
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline and not result_path.exists():
        time.sleep(0.1)
    assert result_path.exists(), (profile_home / "logs" / "desktop-update-handoff.log").read_text(
        encoding="utf-8", errors="replace")

    result = json.loads(result_path.read_text(encoding="utf-8-sig"))
    assert (result["ok"], result["exit_code"]) == (True, 0), result
    assert [w.split(":")[0] for w in result["warnings"]] == ["update"], result


@pytest.mark.platforms("windows")
def test_a_shim_without_its_include_aborts_loudly_and_changes_nothing(tmp_path: Path) -> None:
    """The include cannot be absent from a real tree, so a missing one means a damaged
    checkout. The shim must name it and stop — never re-spell the paths by hand and carry on
    against a guess."""
    shim_dir = tmp_path / "desktop-update"
    shutil.copytree(SHIM_DIR, shim_dir)
    (shim_dir / "home-layout.ps1").unlink()
    home = tmp_path / "home"
    home.mkdir()

    completed = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(shim_dir / "windows.ps1"),
         "-NoUi", "-InstallRoot", str(tmp_path / "checkout")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "HERMES_HOME": str(home)},
        cwd=tmp_path, check=False,
    )

    assert completed.returncode == 3, completed.stdout + completed.stderr
    log = (home / "logs" / "desktop-update-handoff.log").read_text(encoding="utf-8-sig")
    assert "home-layout.ps1 could not be loaded" in log, log
    assert "Nothing was changed" in log, log
    assert not (home / ".hermes-update-result.json").exists(), "an aborted shim published a result"
