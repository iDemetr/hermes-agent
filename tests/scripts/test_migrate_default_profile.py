"""scripts/migrate_default_profile.py -- one-time move of the built-in ``default`` profile
into ``profiles/default/``.

Runs the real script as a subprocess against a temp legacy root (the script is stdlib-only
and must stay import-free). Pins three contracts from the default-profile refactor review:

1. ``profile-exports/`` is machine-level (the export code anchors it to
   ``get_default_hermes_root()``) and must STAY at the root -- never moved under
   ``profiles/default/`` or past exports become invisible to the export flow.
2. The default backup lands as a SIBLING of the root (never inside it, since ``backups/``
   is itself part of the moved set) and the path recorded in the marker must still exist
   afterwards.
3. A profile home (``.../profiles/default`` or any ``profiles/<name>``) is refused as
   ``--root`` even with ``--force``: ``HERMES_HOME`` points there for the default profile
   post-migration, and a bare re-run must not nest the profile one level deeper.
# 4. The machine-owned ``cache/uv`` subtree (``pm.packages.uv_cache_dir``) stays live
#    at the root and out of backups; profile media under ``cache/`` moves.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tarfile
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent.parent.parent
          / "scripts" / "migrate_default_profile.py")


def _run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120,
    )


def _seed_legacy_root(root: Path) -> None:
    """A pre-refactor Hermes root: default-profile data next to shared infra."""
    root.mkdir(parents=True)
    (root / "config.yaml").write_text("model:\n  provider: none\n", encoding="utf-8")
    (root / "state.db").write_bytes(b"sqlite-stub")
    (root / ".env").write_text("SECRET=x\n", encoding="utf-8")
    (root / "memories").mkdir()
    (root / "memories" / "note.md").write_text("hello\n", encoding="utf-8")
    (root / "kanban.db").write_bytes(b"shared")
    (root / "profile-exports").mkdir()
    (root / "profile-exports" / "coder-20260823-120000.tar.gz").write_bytes(b"archive")
    (root / "backups").mkdir()
    (root / "backups" / "old.tar.gz").write_bytes(b"old-backup")


def test_profile_exports_stays_at_root_on_apply(tmp_path: Path) -> None:
    root = tmp_path / "hermes"
    _seed_legacy_root(root)

    result = _run(root, "--apply")

    assert result.returncode == 0, result.stdout + result.stderr
    # Default-profile data moved under profiles/default/ ...
    assert (root / "profiles" / "default" / "config.yaml").is_file()
    assert not (root / "config.yaml").exists()
    assert (root / "profiles" / "default" / "memories" / "note.md").is_file()
    # ... shared infra stays at the root ...
    assert (root / "kanban.db").exists()
    # ... and machine-level exports stay at the root, untouched, never moved under the profile.
    assert (root / "profile-exports" / "coder-20260823-120000.tar.gz").read_bytes() == b"archive"
    assert not (root / "profiles" / "default" / "profile-exports").exists()


def test_default_backup_lands_outside_root_and_marker_path_survives(tmp_path: Path) -> None:
    root = tmp_path / "hermes"
    _seed_legacy_root(root)

    result = _run(root, "--apply")

    assert result.returncode == 0, result.stdout + result.stderr
    backup = next(tmp_path.glob("hermes-pre-default-move-*.tar.gz"))
    assert backup.is_file()
    marker = root / "profiles" / "default" / ".migrated-from-root.json"
    data = json.loads(marker.read_text(encoding="utf-8"))
    recorded = Path(data["backup"])
    assert recorded.resolve() == backup.resolve()
    assert recorded.is_file()  # the restore path the error path / marker point at still resolves
    assert not recorded.is_relative_to(root)  # never inside the moved set


def test_backup_path_inside_root_refused(tmp_path: Path) -> None:
    root = tmp_path / "hermes"
    _seed_legacy_root(root)

    result = _run(root, "--apply", "--backup-path", str(root / "backups" / "x.tar.gz"))

    assert result.returncode == 2
    assert "OUTSIDE the Hermes root" in result.stderr
    assert not (root / "profiles" / "default" / "config.yaml").exists()  # nothing moved


def test_profile_home_refused_as_root_even_with_force(tmp_path: Path) -> None:
    # Post-refactor HERMES_HOME for the default profile IS <root>/profiles/default; a bare
    # re-run there must be refused, never nest the profile one level deeper.
    profile_home = tmp_path / "hermes" / "profiles" / "default"
    profile_home.mkdir(parents=True)
    (profile_home / "config.yaml").write_text("model:\n  provider: none\n", encoding="utf-8")
    (profile_home / "SOUL.md").write_text("# default\n", encoding="utf-8")

    result = _run(profile_home, "--apply", "--force")

    assert result.returncode == 2
    assert "PROFILE home" in result.stderr
    assert not (profile_home / "profiles").exists()  # nothing nested deeper


def test_named_profile_home_refused_as_root(tmp_path: Path) -> None:
    named = tmp_path / "hermes" / "profiles" / "coder"
    named.mkdir(parents=True)
    (named / "config.yaml").write_text("model:\n  provider: none\n", encoding="utf-8")

    result = _run(named, "--apply")

    assert result.returncode == 2
    assert "PROFILE home" in result.stderr


def test_second_apply_is_idempotent_noop(tmp_path: Path) -> None:
    root = tmp_path / "hermes"
    _seed_legacy_root(root)

    first = _run(root, "--apply")
    assert first.returncode == 0, first.stdout + first.stderr
    second = _run(root, "--apply")
    assert second.returncode == 0, second.stdout + second.stderr
    assert "Already migrated" in second.stdout


def test_machine_uv_cache_stays_at_root_and_out_of_backup(tmp_path: Path) -> None:
    root = tmp_path / "hermes"
    _seed_legacy_root(root)
    (root / "cache" / "images").mkdir(parents=True)
    (root / "cache" / "images" / "pic.png").write_bytes(b"img")
    (root / "cache" / "uv").mkdir(parents=True)
    (root / "cache" / "uv" / "wheels.bin").write_bytes(b"w" * 64)

    result = _run(root, "--apply")

    assert result.returncode == 0, result.stdout + result.stderr
    # Profile media moves with the profile ...
    assert (root / "profiles" / "default" / "cache" / "images" / "pic.png").is_file()
    # ... while the machine-owned uv cache stays live at the root, untouched.
    assert (root / "cache" / "uv" / "wheels.bin").read_bytes() == b"w" * 64
    assert not (root / "profiles" / "default" / "cache" / "uv").exists()
    # ... and out of the backup (gigabytes of regenerable wheels must not ride along).
    backup = next(tmp_path.glob("hermes-pre-default-move-*.tar.gz"))
    with tarfile.open(backup, "r:gz") as tf:
        names = tf.getnames()
    assert "cache/images/pic.png" in names
    assert not any(n == "cache/uv" or n.startswith("cache/uv/") for n in names)