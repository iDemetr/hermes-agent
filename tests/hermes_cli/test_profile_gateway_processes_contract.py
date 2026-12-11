"""``find_profile_gateway_processes`` reads a MIGRATED profile home's ``gateway.pid``.

The profile-home layout contract places ``gateway.pid``/``gateway.lock`` under ``<home>/runtime/``,
so the scoped-pid probe's default ``expected_home`` (the file's parent, ``#106406``'s defect class on
a contract-path home) is ``<home>/runtime`` while the records inside are stamped with the real home
``<home>`` — the profile's own live gateway read as ANOTHER profile's and vanished from the process
list. Callers probing the contract path must pass ``expected_home``.
"""

import json
from types import SimpleNamespace
from pathlib import Path

import gateway.status as status


class TestProfileGatewayProcessesContractHomeScoping:
    """``find_profile_gateway_processes()`` (non-strict) probed via the contract path must scope its
    read with ``expected_home``: the record inside is stamped with ``<home>``, the file lives under
    ``<home>/runtime/``, and the caller holds ``<home>`` — only the explicit kwarg ties them."""

    def _fake_profile_with_live_gateway(self, tmp_path, *, stamp_own_home):
        import hermes_cli.gateway as gateway
        import hermes_cli.profiles as profiles_mod

        profile = SimpleNamespace(name="wiki", path=tmp_path / "profiles" / "wiki")
        profile.path.mkdir(parents=True)
        if stamp_own_home:
            stamped_home = profile.path
        else:
            stamped_home = tmp_path / "profiles" / "stranger"
            stamped_home.mkdir()
        record = {
            "pid": 4242,
            "kind": "hermes-gateway",
            "argv": ["python", "-m", "hermes_cli.main", "gateway", "--profile", "wiki"],
            "start_time": 123,
            "hermes_home": str(Path(stamped_home).resolve()),
        }
        pid_path = gateway._pid_file(profile.path)
        pid_path.parent.mkdir(parents=True, exist_ok=True)
        pid_path.write_text(json.dumps(record))
        pid_path.with_name("gateway.lock").write_text(json.dumps(record))

        def _patch_live_process(monkeypatch):
            monkeypatch.setenv("HERMES_HOME", str(tmp_path / "default-home"))
            monkeypatch.setattr(profiles_mod, "list_profiles", lambda: [profile])
            monkeypatch.setattr(status, "is_gateway_runtime_lock_active", lambda lock: True)
            monkeypatch.setattr(status, "_pid_exists", lambda pid: True)
            monkeypatch.setattr(status, "_get_process_start_time", lambda pid: 123)
            monkeypatch.setattr(
                status, "_read_process_cmdline",
                lambda pid: "python -m hermes_cli.main gateway --profile wiki",
            )

        return pid_path, _patch_live_process

    def test_contract_path_home_reports_its_live_gateway(self, tmp_path, monkeypatch):
        """Red-before (#106406, CLI fleet read): the caller probed ``<home>/runtime/gateway.pid``
        naming the file's parent as the probed home, so the same home's live record looked like
        another profile's and the whole process list came back empty."""
        from hermes_cli import gateway

        pid_path, _patch_live_process = self._fake_profile_with_live_gateway(
            tmp_path, stamp_own_home=True
        )
        _patch_live_process(monkeypatch)

        procs = gateway.find_profile_gateway_processes()

        assert [(p.profile, p.pid) for p in procs] == [("wiki", 4242)]
        assert pid_path.exists()
        assert (pid_path.parent / "gateway.lock").exists()

    def test_record_of_another_home_is_never_adopted_nor_unlinked(self, tmp_path, monkeypatch):
        """A record stamped with a DIFFERENT home must yield an empty list and survive the poll:
        a cross-reader never unlinks another home's identity files (the scoped-query contract)."""
        from hermes_cli import gateway

        pid_path, _patch_live_process = self._fake_profile_with_live_gateway(
            tmp_path, stamp_own_home=False
        )
        _patch_live_process(monkeypatch)

        assert gateway.find_profile_gateway_processes() == []
        assert pid_path.exists()
        assert (pid_path.parent / "gateway.lock").exists()
