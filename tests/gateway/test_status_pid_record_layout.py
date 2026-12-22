"""Scoped-lock owner corroboration reads the PID record at the contract location."""

from __future__ import annotations

import json

from gateway import status


def test_scoped_owner_reads_migrated_and_legacy_pid_records(tmp_path, monkeypatch):
    monkeypatch.setattr(status, "_record_looks_like_gateway", lambda record: True)
    monkeypatch.setattr(status, "_scoped_lock_owner_state", lambda pid, start: "same")
    monkeypatch.setattr(status, "_read_process_cmdline", lambda pid: None)

    def probe(migrated: bool):
        home = tmp_path / ("migrated" if migrated else "legacy")
        pid_path = home / ("runtime/gateway.pid" if migrated else "gateway.pid")
        pid_path.parent.mkdir(parents=True, exist_ok=True)
        record = {"pid": 4242, "start_time": 111, "hermes_home": str(home)}
        pid_path.write_text(json.dumps(record), encoding="utf-8")
        seen = {}
        monkeypatch.setattr(status, "_read_json_file", lambda path: (seen.update(path=path), record)[1])

        result = status._validated_scoped_lock_gateway_owner(record)

        assert result is not None
        assert result[0] == 4242 and result[1] == 111 and result[2] == home.resolve()
        assert seen["path"] == pid_path

    probe(True)
    probe(False)
