#!/usr/bin/env python3
"""Guard a patch branch against silently reverting upstream code.

A patch branch may change upstream's files; it may not drop upstream's code or
delete upstream's files outside the patch's own delta. The Oct 2026 rerere
rebase broke both halves of that rule at once: 65 files lost upstream code and
292 files were deleted outright, and the gateway could not start afterwards.

The check has three parts, all measured against UPSTREAM:

  1. DELETION  - a file upstream has and the branch does not.
  2. REVERSION - a symbol upstream defines that the branch's version of the
                 same file does not. A symbol is a module-level function or
                 class: upstream's own entry points, which a patch rewrites
                 but does not delete. A missing symbol is a caller that will
                 raise at runtime - the exact failure the Oct 2026 rebase
                 produced. A RENAME is not a loss: the body is still there.
  3. STALE     - a file the patch touched whose divergence from upstream is
                 far larger than the patch's own delta for it: the signature
                 of a stale conflict resolution, where the branch kept an OLD
                 copy of the file.

Part 3 needs the patch's own delta, which the branch's history knows: the
commits BEFORE the rebase. The guard therefore also takes the branch's
"intent base" - the commit the patch series was originally built on - and
compares the branch against it. With ``--intent-base`` the check is exact;
without it, parts 1 and 2 still run.

Usage:
  python scripts/check_patch_branch.py <branch> [<upstream-ref>] [--intent-base <rev>]

Exit codes: 0 clean, 1 violations, 2 usage error.
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

# How many times larger than the patch's own delta a file's divergence from
# upstream may be before it is called a stale copy. Upstream moves constantly,
# so a patched file legitimately differs from upstream by the patch's size
# PLUS whatever upstream changed since; the factor bounds that noise.
SCALE_FACTOR = 6
SCALE_FLOOR = 40


def git(*args: str) -> str:
    """Run git in the CURRENT repository.

    The guard must judge the repository it is run in, not the checkout this
    script happens to live in: the branch under test may live in a worktree or
    a scratch repository.
    """
    proc = subprocess.run(["git", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    return proc.stdout if proc.returncode == 0 else ""


class BlobReader:
    """Reads many blobs from one revision through a single git process."""

    def __init__(self, rev: str):
        self.rev = rev
        self._proc: subprocess.Popen | None = None
        self._cache: dict[str, bytes | None] = {}

    def _ensure(self) -> subprocess.Popen:
        if self._proc is None:
            self._proc = subprocess.Popen(
                ["git", "cat-file", "--batch"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return self._proc

    def get(self, path: str) -> bytes | None:
        if path in self._cache:
            return self._cache[path]
        proc = self._ensure()
        assert proc.stdin and proc.stdout
        proc.stdin.write(f"{self.rev}:{path}\n".encode())
        proc.stdin.flush()
        header = proc.stdout.readline().decode("utf-8", "replace").strip()
        if not header or header.endswith("missing"):
            self._cache[path] = None
            return None
        parts = header.split()
        if len(parts) < 3:
            self._cache[path] = None
            return None
        size = int(parts[2])
        data = proc.stdout.read(size)
        proc.stdout.read(1)
        self._cache[path] = data
        return data

    def close(self) -> None:
        if self._proc is not None:
            try:
                assert self._proc.stdin
                self._proc.stdin.close()
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()
            self._proc = None


def tree_files(rev: str) -> set[str]:
    return set(git("ls-tree", "-r", "--name-only", rev).splitlines())


def is_text(data: bytes) -> bool:
    if b"\0" in data[:8000]:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def module_bodies(reader: BlobReader, path: str) -> dict[str, str] | None:
    """Each module-level function/class, mapped to its body WITHOUT the def line.

    The body is what a rename keeps: a renamed function keeps its body, so a
    body match means the code is still there under a new name.
    """
    data = reader.get(path)
    if data is None or not is_text(data):
        return None
    try:
        source = data.decode("utf-8")
        tree = ast.parse(source)
    except (SyntaxError, UnicodeDecodeError):
        return None
    bodies: dict[str, str] = {}
    lines = source.splitlines()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = node.lineno - 1
            end = getattr(node, "end_lineno", node.lineno) or node.lineno
            body = [line for line in lines[start:end]
                    if not line.lstrip().startswith(("def ", "async def ", "class "))]
            bodies[node.name] = "\n".join(body).strip()
    return bodies


def numstat(a: str, b: str) -> dict[str, int]:
    """Lines changed per file between two revisions (git's own count)."""
    out = git("diff", "--numstat", a, b)
    sizes: dict[str, int] = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added, removed, name = parts
        if added.isdigit() and removed.isdigit():
            sizes[name] = int(added) + int(removed)
    return sizes


def main(argv: list[str]) -> int:
    args = list(argv[1:])
    if not args:
        print(__doc__)
        return 2
    intent_base = ""
    if "--intent-base" in args:
        index = args.index("--intent-base")
        if index + 1 >= len(args):
            print("--intent-base needs a revision")
            return 2
        intent_base = args[index + 1]
        del args[index:index + 2]
    branch = args[0]
    upstream = args[1] if len(args) > 1 else "origin/main"

    for label, rev in (("branch", branch), ("upstream", upstream)):
        if not git("rev-parse", "--verify", rev).strip():
            print(f"no such {label}: {rev}")
            return 2

    base = git("merge-base", branch, upstream).strip()
    print(f"branch   {branch}")
    print(f"upstream {upstream}")
    print(f"base     {base}")
    if intent_base:
        print(f"intent   {intent_base}  (the commit the patch series was built on)")
    print()

    branch_files = tree_files(branch)
    upstream_files = tree_files(upstream)

    # 1. deletions.
    lost_files = sorted(upstream_files - branch_files)
    if lost_files:
        print(f"DELETIONS: {len(lost_files)} file(s) upstream has and the branch does not:")
        for path in lost_files:
            print(f"  D {path}")
        print()

    upstream_reader = BlobReader(upstream)
    branch_reader = BlobReader(branch)
    try:
        # 2. reversions: a symbol upstream defines that the branch dropped.
        touched = set(git("diff", "--name-only", f"{upstream}..{branch}").splitlines())
        candidates = sorted(p for p in touched
                            if p in branch_files and p in upstream_files
                            and p.endswith(".py"))
        reversions = []
        for path in candidates:
            upstream_bodies = module_bodies(upstream_reader, path)
            branch_bodies = module_bodies(branch_reader, path)
            if upstream_bodies is None or branch_bodies is None:
                continue
            missing = sorted(set(upstream_bodies) - set(branch_bodies))
            if not missing:
                continue
            still_missing = []
            for name in missing:
                body = upstream_bodies[name]
                if body and body in branch_bodies.values():
                    continue  # renamed, not dropped
                still_missing.append(name)
            if still_missing:
                reversions.append((path, still_missing))
        if reversions:
            print(f"REVERSIONS: {len(reversions)} file(s) where the branch dropped upstream's symbols:")
            for path, missing in reversions:
                print(f"  R {path}  {', '.join(missing[:6])}"
                      + (f" (+{len(missing) - 6} more)" if len(missing) > 6 else ""))
            print()
            # A dropped symbol in a TEST file is usually a RENAME with a changed
            # body (the patch changed what the test asserts, so the body no
            # longer matches). It is reported, but it does not refuse the
            # branch: the source files are what a caller imports.
            test_only = [entry for entry in reversions
                         if entry[0].startswith(("tests/", "test_"))]
            if test_only and len(test_only) == len(reversions):
                print("NOTE: the dropped symbols are all in test files (renamed tests).")
                print("      Check them by hand; the branch is not refused for this alone.")
                print()
                reversions = []

        # 3. stale copies: the branch's divergence from upstream dwarfs the
        #    patch's own delta for that file.
        stale = []
        if intent_base:
            patch_files = set(git("diff", "--name-only", f"{intent_base}..{branch}").splitlines())
            patch_sizes = numstat(intent_base, branch)
            upstream_sizes = numstat(upstream, branch)
            for path in sorted(patch_files & set(candidates)):
                delta = patch_sizes.get(path, 0)
                divergence = upstream_sizes.get(path, 0)
                if divergence > max(SCALE_FLOOR, delta * SCALE_FACTOR):
                    stale.append((path, delta, divergence))
            if stale:
                print(f"STALE COPIES: {len(stale)} file(s) whose divergence from upstream is far "
                      f"larger than the patch's own delta:")
                for path, delta, divergence in stale:
                    print(f"  S {path}  (patch delta {delta} lines, branch differs from upstream by {divergence})")
                print()
    finally:
        upstream_reader.close()
        branch_reader.close()

    if not lost_files and not reversions and not stale:
        print("clean: no upstream deletions, no upstream reversions, no stale copies")
        return 0
    print("REFUSED: the branch drops upstream code. Fix the branch (a rebase with")
    print("rerere DISABLED), then re-run this check.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
