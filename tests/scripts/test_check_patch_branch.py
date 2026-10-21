"""The patch-branch guard: a branch that reverts upstream must be caught.

The guard is the gate the Oct 2026 rerere rebase needed: a branch can keep every
file and still have LOST upstream's code, and the file-list gate sees nothing.
These tests build a throwaway repository (its OWN git dir, never the
checkout's) with a branch that drops an upstream symbol and one that does not,
and ask the guard to tell them apart.
"""
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUARD = REPO / "scripts" / "check_patch_branch.py"


def _env(home: Path) -> dict:
    return {
        "GIT_CONFIG_GLOBAL": str(home / "gitconfig"),
        "GIT_CONFIG_SYSTEM": str(home / "gitconfig-system"),
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e",
        "PATH": "/usr/bin:/bin", "HOME": str(home),
        "SYSTEMROOT": "C:\\Windows",
    }


def _git(work: Path, env: dict, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=work, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)
    return proc.stdout.strip()


def _make_repo(tmp_path: Path, files: dict[str, str]) -> tuple[Path, dict]:
    work = tmp_path / "repo"
    work.mkdir()
    env = _env(tmp_path)
    _git(work, env, "init", "-q")
    for name, content in files.items():
        target = work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(work, env, "add", "-A")
    _git(work, env, "commit", "-q", "-m", "base")
    return work, env


def _guard(branch: str, upstream: str, work: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GUARD), branch, upstream],
        cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def test_guard_reports_a_dropped_upstream_symbol(tmp_path):
    """A branch that keeps every file but drops one of upstream's functions is REFUSED."""
    work, env = _make_repo(tmp_path, {
        "mod.py": "def kept() -> int:\n    return 1\n\n\ndef dropped() -> int:\n    return 2\n",
    })
    base = _git(work, env, "rev-parse", "HEAD")
    (work / "mod.py").write_text("def kept() -> int:\n    return 1\n", encoding="utf-8")
    _git(work, env, "add", "-A")
    _git(work, env, "commit", "-q", "-m", "drop a function")
    branch = _git(work, env, "rev-parse", "HEAD")

    proc = _guard(branch, base, work)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "REVERSIONS" in proc.stdout
    assert "dropped" in proc.stdout


def test_guard_accepts_a_branch_that_only_adds(tmp_path):
    """A branch that keeps upstream's symbols and adds its own is clean."""
    work, env = _make_repo(tmp_path, {
        "mod.py": "def kept() -> int:\n    return 1\n",
    })
    base = _git(work, env, "rev-parse", "HEAD")
    (work / "mod.py").write_text(
        "def kept() -> int:\n    return 1\n\n\ndef added() -> int:\n    return 2\n", encoding="utf-8")
    _git(work, env, "add", "-A")
    _git(work, env, "commit", "-q", "-m", "add a function")
    branch = _git(work, env, "rev-parse", "HEAD")

    proc = _guard(branch, base, work)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "clean" in proc.stdout


def test_guard_reports_a_deleted_file(tmp_path):
    """A file upstream has and the branch does not is a DELETION."""
    work, env = _make_repo(tmp_path, {"keep.py": "x = 1\n", "gone.py": "y = 2\n"})
    base = _git(work, env, "rev-parse", "HEAD")
    (work / "gone.py").unlink()
    _git(work, env, "add", "-A")
    _git(work, env, "commit", "-q", "-m", "delete a file")
    branch = _git(work, env, "rev-parse", "HEAD")

    proc = _guard(branch, base, work)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "DELETIONS" in proc.stdout
    assert "gone.py" in proc.stdout
