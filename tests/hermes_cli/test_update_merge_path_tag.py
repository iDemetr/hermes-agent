"""A custom-branch merge path leaves its recovery anchor in the tag policy's spelling.

The merge path used to leave a flat `pre-update-<ts>` tag, outside the three namespaces
`hermes-git-branches/references/tag-policy.md` defines and `scripts/tag_policy.py` enforces.
The anchor is `update/<branch>-<ts>`, the full branch name with `/` flattened to `-`, annotated.
"""

from __future__ import annotations

import re
import subprocess
from types import SimpleNamespace

from hermes_cli import update_cmd


def _git(repo, *args, check=True):
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=check)


def _commit(repo, name, text):
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "commit", "-q", "-m", f"add {name}")
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def test_merge_path_leaves_annotated_update_tag(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "commit.gpgsign", "false")
    _commit(repo, "shared.txt", "shared\n")
    _git(repo, "checkout", "-q", "-b", "topic/custom-lane")
    local = _commit(repo, "local.txt", "local\n")
    _git(repo, "checkout", "-q", "main")
    upstream = _commit(repo, "upstream.txt", "upstream\n")
    _git(repo, "update-ref", "refs/remotes/origin/main", upstream)
    _git(repo, "checkout", "-q", "topic/custom-lane")

    monkeypatch.setattr(update_cmd, "_m", lambda: SimpleNamespace(PROJECT_ROOT=repo))
    update_cmd._reconcile_diverged_checkout(["git"], "main", None)

    tags = _git(repo, "tag", "--list").stdout.split()
    assert len(tags) == 1, tags
    tag = tags[0]
    assert re.fullmatch(r"update/topic-custom-lane-\d{8}-\d{6}", tag), tag
    assert _git(repo, "cat-file", "-t", tag).stdout.strip() == "tag", "the anchor must be annotated"
    assert _git(repo, "rev-parse", f"{tag}^{{commit}}").stdout.strip() == local
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    parents = _git(repo, "rev-list", "--parents", "-n", "1", head).stdout.split()[1:]
    assert sorted(parents) == sorted([local, upstream])
