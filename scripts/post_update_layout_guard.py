#!/usr/bin/env python3
"""Stage-2 layout contract guard: three read-only gates, reported separately.

Run this in Stage 2 of the safe update, after ``hermes update`` has exited and the local
patches are restored. It is deliberately NOT wired into ``hermes update`` or
``hermes_cli/post_update.py``: those steps run BEFORE the patch restore, on a tree that is
about to change again, and a gate whose verdict is discarded is worse than no gate.

Nothing here starts a process, writes a home, or rolls anything back.

    python scripts/post_update_layout_guard.py
    python scripts/post_update_layout_guard.py --base <pre-update-sha>
    python scripts/post_update_layout_guard.py --fleet --json > logs/update/guard.json

Exit codes:
    0  every gate is green (accepted findings are printed, never hidden)
    1  needs triage: fix the site, or add a REVIEWED baseline entry carrying a reason
    2  the guard itself could not run (no git, unreadable baseline, contract generator)
"""

from __future__ import annotations

import ast
import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _entry in (REPO_ROOT, SCRIPTS_DIR):
    if str(_entry) not in sys.path:
        sys.path.insert(0, str(_entry))

import hermes_constants  # the repo root has to be importable first
import hermes_home_layout as layout
import hermes_home_layout_check as checker
from scripts.code_health import gitio, py_rules
from scripts.code_health.config import RULES_BY_ID, in_scope, rule_applies
from scripts.code_health.measure import _python_comments
from scripts.code_health.model import FileMeasure, Finding
from scripts.code_health.report import apply_allows, format_findings, verdict

import generate_home_layout_contract as contract

BASELINE_NAME = "layout_guard_baseline.json"
#: The sides a Stage-2 run judges. ``install`` is excluded on purpose: the install root is
#: rewritten wholesale by an update, and every row in its table is an identity row.
DEFAULT_SIDES = (layout.DATA, layout.PROFILE)


@dataclass(frozen=True)
class Accepted:
    """One finding the guard accepts, with the reason a reviewer needs to judge it again."""

    side: str
    bucket: str
    name: str
    reason: str


def default_baseline_path() -> Path:
    """The reviewed baseline next to this script (a test overrides it, never the live one)."""
    return SCRIPTS_DIR / BASELINE_NAME


def load_baseline(path: Path | None) -> tuple[Accepted, ...]:
    """Parse the baseline; an entry without a reason is rejected, not defaulted.

    A waiver whose reason is empty is the "absorbed silently into a growing baseline" failure
    this guard exists to prevent, so it fails closed at load time.
    """
    if path is None or not path.exists():
        return ()
    payload = json.loads(path.read_text(encoding="utf-8"))
    entries = payload.get("accepted") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise ValueError(f"{path}: expected an object with an `accepted` list")
    accepted: list[Accepted] = []
    for index, row in enumerate(entries):
        if not isinstance(row, dict):
            raise ValueError(f"{path}: accepted[{index}] is not an object")
        missing = [key for key in ("side", "bucket", "name", "reason") if not row.get(key)]
        if missing:
            raise ValueError(f"{path}: accepted[{index}] has no {', '.join(missing)}")
        accepted.append(Accepted(row["side"], row["bucket"], row["name"], row["reason"]))
    return tuple(accepted)


def _frame(path: str, text: str) -> FileMeasure:
    """A file measure holding only what the allow rule needs: its lines and real comments."""
    frame = FileMeasure(path, lines=text.splitlines())
    frame.comments = _python_comments(text)
    return frame


def _hx014_rows(text: str) -> list[int]:
    """Line numbers the HX014 checker reports in *text*.

    The checker alone, not the whole measurer: HX014 is an AST rule, and the measurable
    question here is one rule over a handful of files, not the health lane's full inventory.
    """
    tree = py_rules.canonical_tree(ast.parse(text))
    return sorted(set(py_rules.CHECKERS["HX014"](tree, py_rules.Ctx())))


def _new_hx014(repo: Path, base: str, head: str | None, changes: list) -> list[Finding]:
    """HX014 sites that were NOT in the base version of the same file.

    Both sides are compared as a multiset of their code lines (comments stripped by the same
    tokenizer the allow rule uses), so a site that survived an edit above it is the same site,
    and only the surplus occurrences are new. A file that does not parse is a finding of its
    own: "no hits" must never be how an unjudged file reads.
    """
    renamed = {c.new: c.old for c in changes if c.new}
    found: list[Finding] = []
    frames: dict[str, FileMeasure] = {}
    for change in changes:
        if not change.new or in_scope(change.new) != "py":
            continue
        if not rule_applies(RULES_BY_ID["HX014"], change.new):
            continue  # the rule's own path scope (tests are out of it), not a second list
        text = gitio.read_file(repo, head, change.new)
        if text is None:
            continue
        try:
            head_rows = _hx014_rows(text)
        except SyntaxError as exc:
            found.append(Finding(change.new, "MEASURE", "<module>", exc.lineno or 1,
                                 f"does not parse: {exc.msg}"))
            continue
        before = Counter()
        base_text = gitio.read_file(repo, base, renamed.get(change.new, change.new))
        if base_text is not None:
            before_frame = _frame(renamed.get(change.new, change.new), base_text)
            try:
                before = Counter(before_frame.code_line(row) for row in _hx014_rows(base_text))
            except SyntaxError:
                before = Counter()  # a base that did not parse had no judgeable site
        frame = _frame(change.new, text)
        frames[change.new] = frame
        seen: Counter[str] = Counter()
        for row in head_rows:
            key = frame.code_line(row)
            seen[key] += 1
            if seen[key] <= before[key]:
                continue
            found.append(Finding(change.new, "HX014", "<module>", row,
                                 frame.source_line(row).strip()))
    apply_allows(found, frames)
    return found


def gate_hx014(repo: Path, base: str, head: str | None) -> tuple[int, list[str]]:
    """Gate 1: a NEW reader joining a contract name onto a home by hand."""
    changes = gitio.changed_files(repo, base, head)
    finding_list = _new_hx014(repo, base, head, changes)
    blocking, _advisory = verdict(finding_list)
    measured = sum(1 for c in changes
                   if c.new and in_scope(c.new) == "py"
                   and rule_applies(RULES_BY_ID["HX014"], c.new))
    lines = [f"base {base[:12]}..{head or 'working tree'}, {len(changes)} changed path(s), "
             f"{measured} measured .py file(s)"]
    if not finding_list:
        lines.append("OK: no new HX014 site")
    else:
        lines.append(format_findings(finding_list))
    return blocking, lines


def _failing_rows(report) -> list[tuple[str, str, str]]:
    """Every finding that makes ``report.is_failure`` true, as ``(bucket, name, detail)``."""
    rows = [("misplaced", entry.name, f"belongs at {entry.belongs}") for entry in report.misplaced]
    rows += [("undeclared", name, "no table declares this name") for name in report.undeclared]
    rows += [
        ("duplicates", entry.name, f"also at {entry.destination}; a reader gets {entry.serves}")
        for entry in report.duplicates
    ]
    rows += [
        ("shadows", entry.path, f"reuses the declared name {entry.declared_by!r}")
        for entry in report.shadows
    ]
    return rows


def _parse_home(text: str) -> tuple[str, Path]:
    """``SIDE=PATH`` for ``--home``: a temp home in a test, a rescue copy in a triage."""
    side, _, raw = text.partition("=")
    if side not in DEFAULT_SIDES or not raw:
        raise argparse.ArgumentTypeError(
            f"expected SIDE=PATH with SIDE in {', '.join(DEFAULT_SIDES)}, got {text!r}")
    return side, Path(raw)


def _sides_for(sides: Sequence[str], fleet: bool,
               overrides: Iterable[tuple[str, Path]] = ()) -> list[tuple[str, Path]]:
    """``(side, home)`` pairs to judge. A home named twice is judged once."""
    given = dict(overrides)
    resolved = {
        layout.DATA: hermes_constants.get_default_hermes_root(),
        layout.PROFILE: hermes_constants.get_hermes_home(),
    }
    pairs = [(side, given.get(side) or resolved[side]) for side in sides]
    if fleet:
        # Lazy: the profiles module drags the hermes_cli package in, and a default Stage-2
        # run judges only the two roots that always exist.
        from hermes_cli.profiles import profiles_to_serve

        pairs += [(layout.PROFILE, home) for _name, home in profiles_to_serve(multiplex=True)]
    unique: dict[Path, tuple[str, Path]] = {}
    for side, home in pairs:
        unique.setdefault(home.resolve(), (side, home))
    return list(unique.values())


def _gate_home(sides: Sequence[str], fleet: bool, accepted: Sequence[Accepted],
               overrides: Iterable[tuple[str, Path]] = ()) -> tuple[int, list[str]]:
    """Gate 2: the validator over every judged home, with the reviewed baseline applied."""
    reasons = {(row.side, row.bucket, row.name): row.reason for row in accepted}
    used: set[tuple[str, str, str]] = set()
    failures = 0
    lines: list[str] = []
    for side, home in _sides_for(sides, fleet, overrides):
        report = checker.check_home(side, home)
        rows = _failing_rows(report)
        if not rows:
            lines.append(f"OK   {side:<7} {home}")
            continue
        lines.append(f"     {side:<7} {home}")
        for bucket, name, detail in rows:
            key = (side, bucket, name)
            if key in reasons:
                used.add(key)
                lines.append(f"  accepted  {bucket:11} {name}  -- {reasons[key]}")
                continue
            failures += 1
            lines.append(f"  FAIL      {bucket:11} {name}  {detail}")
    for key in sorted(set(reasons) - used):
        failures += 1
        lines.append(f"  FAIL      stale baseline entry {key[0]}/{key[1]}/{key[2]}: "
                     "the finding is gone, delete the entry so the next one is noticed")
    return failures, lines


def gate_contract() -> tuple[int, list[str]]:
    """Gate 3: a table edit that skipped regeneration."""
    differing = contract.check()
    if not differing:
        return 0, ["OK: every generated target matches the tables"]
    lines = [f"FAIL: {len(differing)} generated target(s) differ from the tables"]
    lines += [f"  {path}" for path in differing]
    lines.append("  fix: python scripts/generate_home_layout_contract.py")
    return len(differing), lines


def _emit(json_mode: bool, gates: Sequence[tuple[str, int, list[str]]]) -> None:
    if json_mode:
        payload = {
            "is_failure": any(failures for _name, failures, _lines in gates),
            "gates": [
                {"gate": name, "is_failure": bool(failures), "findings": failures, "report": lines}
                for name, failures, lines in gates
            ],
        }
        print(json.dumps(payload, indent=2))
        return
    for name, failures, lines in gates:
        print(f"== {name} == {'FAIL' if failures else 'OK'}")
        for line in lines:
            print(f"  {line}")
        print()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, default=REPO_ROOT,
                        help="The checkout the update rewrote (default: this script's repo).")
    parser.add_argument("--base", help="Pre-update revision (default: merge-base with origin/main).")
    parser.add_argument("--head", help="Revision to judge (default: the working tree).")
    parser.add_argument("--side", action="append", choices=DEFAULT_SIDES,
                        help="A home side to judge; repeatable (default: data and profile).")
    parser.add_argument("--fleet", action="store_true",
                        help="Also judge every served named profile (measured cost, off by default).")
    parser.add_argument("--home", action="append", type=_parse_home, dest="homes", metavar="SIDE=PATH",
                        help="Judge this home for SIDE instead of the resolved one; repeatable.")
    parser.add_argument("--baseline", type=Path,
                        help=f"Accepted-findings baseline (default: {BASELINE_NAME}).")
    parser.add_argument("--no-baseline", action="store_true",
                        help="Judge every finding; pre-existing ones fail this run.")
    parser.add_argument("--json", action="store_true", help="Machine-readable result.")
    args = parser.parse_args(argv)

    repo = args.repo.resolve()
    try:
        base = args.base or gitio.default_base(repo)
        baseline_path = None if args.no_baseline else (args.baseline or default_baseline_path())
        accepted = load_baseline(baseline_path)
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"post-update layout guard could not start: {exc}", file=sys.stderr)
        return 2

    sides = tuple(args.side) if args.side else DEFAULT_SIDES
    gates = [
        ("gate 1: HX014", *gate_hx014(repo, base, args.head)),
        ("gate 2: home layout", *_gate_home(sides, args.fleet, accepted, args.homes or ())),
        ("gate 3: generated contract", *gate_contract()),
    ]
    _emit(args.json, gates)
    if any(failures for _name, failures, _lines in gates):
        print("needs triage: fix each site, or add a reviewed entry to the guard baseline "
              "with a reason (a stale entry fails the next run).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
