"""Default-profile identity detection in ``hermes_cli.container_boot``.

Deliberately a separate module from ``test_container_boot.py``: that one is
``platforms("linux")``-gated (its autouse fixture patches ``os.getuid``/``os.getgid``
and assumes the container's ``/proc``), so a regression in ``_has_identity`` could
only ever be caught inside the image. This test is pure filesystem and *calls* the
function — the only way to reach a module-level name that a merge forgot to keep.
"""
from __future__ import annotations

from pathlib import Path

from hermes_cli.container_boot import _has_identity


def test_has_identity_is_true_only_for_a_directory_with_a_marker(tmp_path: Path) -> None:
    assert _has_identity(tmp_path) is False

    (tmp_path / "logs").mkdir()  # populated, but not an identity marker
    (tmp_path / "notes.txt").write_text("not a marker\n", encoding="utf-8")
    assert _has_identity(tmp_path) is False

    (tmp_path / "config.yaml").write_text("profile: default\n", encoding="utf-8")
    assert _has_identity(tmp_path) is True
