#!/usr/bin/env python3
"""Report what a Hermes home's root holds that the layout contract does not account for.

Thin wrapper around ``hermes_home_layout_check.py``: all the judgement lives in the
module, and this resolves the home for a side (which the module deliberately does not
do, so it stays testable against a temp directory) and turns a report into an exit
status.

Usage::

    python scripts/check_home_layout.py                          # this process's profile home
    python scripts/check_home_layout.py --side data              # the data root
    python scripts/check_home_layout.py --home /path/to/home     # a home you name
    python scripts/check_home_layout.py --json                   # machine-readable

Exit status is 1 when the report has misplaced or undeclared entries -- a name in the
wrong place, or a name no table accounts for -- and 0 otherwise. Unmanaged entries
(``.git`` and friends) and populated legacy paths are reported but never fail: neither
is Hermes's to fix, and a check that cried wolf over them would be a check nobody ran.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import hermes_constants  # noqa: E402  (the repo root has to be importable first)
import hermes_home_layout as layout  # noqa: E402
import hermes_home_layout_check as checker  # noqa: E402


def resolve_home(side: str) -> Path:
    """The home a real process is running against for *side*.

    The two sides are different trees, so the resolver differs too: the profile side
    is this process's own home (override, ``HERMES_HOME``, platform default, in that
    order), and the data side is the root that holds every profile.
    """
    if side == layout.PROFILE:
        return hermes_constants.get_hermes_home()
    return hermes_constants.get_default_hermes_root()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--side",
        choices=(layout.PROFILE, layout.DATA),
        default=layout.PROFILE,
        help="Which root to check: a profile home (default) or the data root.",
    )
    parser.add_argument(
        "--home",
        type=Path,
        help="The home to check. Defaults to the resolved home for --side.",
    )
    parser.add_argument("--json", action="store_true", help="Print the report as JSON.")
    args = parser.parse_args(argv)

    home = args.home if args.home is not None else resolve_home(args.side)
    report = checker.check_home(args.side, home)
    print(json.dumps(report.as_dict(), indent=2) if args.json else report.render(), end="")
    return 1 if report.is_failure else 0


if __name__ == "__main__":
    sys.exit(main())
