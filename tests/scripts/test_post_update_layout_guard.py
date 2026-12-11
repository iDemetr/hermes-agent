"""Behaviour of the Stage-2 layout contract guard.

Every home here is a temp directory, and every repo is a temp git checkout the test builds:
the guard's whole job is judging trees, and a test that pointed either at the live one would
be exercising the operator's home instead of the rule.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import scripts.post_update_layout_guard as guard

_SITE = 'home = Path("x")\np = home / "state.db"\n'


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, timeout=120).stdout.strip()


def _commit(repo: Path, files: dict[str, str]) -> str:
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "step")
    return _git(repo, "rev-parse", "HEAD")


def _repo(tmp_path: Path, base_files: dict[str, str] | None = None) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    return repo, _commit(repo, base_files or {"pkg/keep.py": "VALUE = 1\n"})


def test_a_new_reader_that_joins_a_contract_name_fails_and_names_the_site(tmp_path):
    """The card's planted case: `get_hermes_home() / "state.db"` in a file the update added."""
    repo, base = _repo(tmp_path)
    _commit(repo, {"pkg/new_reader.py": 'from pathlib import Path\n\n' + _SITE})

    failures, lines = guard.gate_hx014(repo, base, None)

    assert failures == 1, "\n".join(lines)
    assert "pkg/new_reader.py:4" in "\n".join(lines), "the verdict must name the site"


def test_a_site_already_present_at_base_is_not_new(tmp_path):
    """Editing a file that already had the site does not make the site arrive with the update."""
    repo, base = _repo(tmp_path, {"pkg/old.py": 'from pathlib import Path\n\n' + _SITE,
                                  "pkg/keep.py": "VALUE = 1\n"})
    _commit(repo, {"pkg/keep.py": "VALUE = 2\n"})

    failures, lines = guard.gate_hx014(repo, base, None)

    assert failures == 0, "\n".join(lines)


def test_a_second_identical_site_in_a_modified_file_is_new(tmp_path):
    """Both sides are multisets: one surviving copy does not excuse the copy added beside it."""
    repo, base = _repo(tmp_path, {"pkg/old.py": 'from pathlib import Path\n\n' + _SITE})
    _commit(repo, {"pkg/old.py": 'from pathlib import Path\n\n' + _SITE + 'q = home / "state.db"\n'})

    failures, lines = guard.gate_hx014(repo, base, None)

    assert failures == 1, "\n".join(lines)
    assert "\n".join(lines).count("pkg/old.py:") == 1, "only the surplus occurrence is new"


def test_an_allow_comment_with_a_reason_waives_the_new_site(tmp_path):
    """The repo's one waiver mechanism, read from the real comment tokens."""
    repo, base = _repo(tmp_path)
    waived = ('home = Path("x")\n'
              'p = home / "state.db"  # health: allow HX014 -- seeded by the test on purpose\n')
    _commit(repo, {"pkg/new_reader.py": waived})

    failures, lines = guard.gate_hx014(repo, base, None)

    assert failures == 0, "\n".join(lines)
    assert "seeded by the test on purpose" in "\n".join(lines), "an accepted site stays visible"


def test_an_unparseable_new_file_is_a_finding_not_a_pass(tmp_path):
    """"No hits" must never be how a file the gate could not judge reads."""
    repo, base = _repo(tmp_path)
    _commit(repo, {"pkg/broken.py": "def broken(:\n    pass\n"})

    failures, lines = guard.gate_hx014(repo, base, None)

    assert failures == 1, "\n".join(lines)
    assert "does not parse" in "\n".join(lines)


def test_a_clean_update_passes_gate_1(tmp_path):
    """The remedy the guard points at is itself clean."""
    repo, base = _repo(tmp_path)
    _commit(repo, {"pkg/reader.py":
                   'from hermes_constants import get_hermes_home_path\n\n'
                   'p = get_hermes_home_path("telemetry", category="state")\n'})

    assert guard.gate_hx014(repo, base, None)[0] == 0


def test_a_planted_entry_in_a_temp_home_fails_gate_2_and_a_baseline_accepts_it(tmp_path):
    """The pre-existing-finding story: named, reasoned, and visible without failing the run."""
    home = tmp_path / "home"
    (home / "stray-from-a-test").mkdir(parents=True)

    failures, lines = guard._gate_home(("data",), False, (), (("data", home),))
    assert failures == 1 and "stray-from-a-test" in "\n".join(lines)

    accepted = (guard.Accepted("data", "undeclared", "stray-from-a-test", "the operator keeps it"),)
    failures, lines = guard._gate_home(("data",), False, accepted, (("data", home),))
    assert failures == 0, "\n".join(lines)
    assert "the operator keeps it" in "\n".join(lines), "an accepted finding is printed, not hidden"


def test_a_stale_baseline_entry_fails_the_next_run(tmp_path):
    """A waiver that outlives its finding is how a baseline starts hiding new ones."""
    home = tmp_path / "home"
    home.mkdir()
    accepted = (guard.Accepted("data", "undeclared", "already-fixed", "was here on 2026-11-12"),)

    failures, lines = guard._gate_home(("data",), False, accepted, (("data", home),))

    assert failures == 1
    assert "stale baseline entry" in "\n".join(lines)


@pytest.mark.parametrize("reason", ["", None], ids=["empty", "missing"])
def test_a_baseline_entry_without_a_reason_is_rejected_at_load(tmp_path, reason):
    """A waiver without a reason is the silent absorption this guard exists to prevent."""
    path = tmp_path / "baseline.json"
    row = {"side": "data", "bucket": "undeclared", "name": "x"}
    if reason is not None:
        row["reason"] = reason
    path.write_text(json.dumps({"accepted": [row]}), encoding="utf-8")

    with pytest.raises(ValueError, match="reason"):
        guard.load_baseline(path)


def test_main_fails_on_a_planted_site_and_passes_a_clean_update(tmp_path, capsys, monkeypatch):
    """The acceptance path: non-zero and the site named; a clean tree exits 0.

    Gate 3 is stubbed: it reads the generated contract's operator-side copies under the install
    root, which the test IO guard forbids on purpose, and the generator has its own tests.
    """
    monkeypatch.setattr(guard, "gate_contract", lambda: (0, ["OK: stubbed in the unit test"]))
    home = tmp_path / "home"
    home.mkdir()
    repo, base = _repo(tmp_path)
    args = ["--repo", str(repo), "--base", base, "--side", "data",
            "--home", f"data={home}", "--no-baseline"]

    _commit(repo, {"pkg/new_reader.py": 'from pathlib import Path\n\n' + _SITE})
    assert guard.main(args) == 1
    assert "pkg/new_reader.py:4" in capsys.readouterr().out

    _git(repo, "reset", "-q", "--hard", base)
    assert guard.main(args) == 0
