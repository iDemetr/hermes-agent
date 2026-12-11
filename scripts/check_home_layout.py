#!/usr/bin/env python3
"""Report what a Hermes home's root holds that the layout contract does not account for.

Thin wrapper around ``hermes_home_layout_check.py``: all the judgement lives in the
module, and this resolves the home for a side (which the module deliberately does not
do, so it stays testable against a temp directory) and turns a report into an exit
status.

Usage::

    python scripts/check_home_layout.py                          # this process's profile home
    python scripts/check_home_layout.py --side data              # the data root
    python scripts/check_home_layout.py --side install           # the install root
    python scripts/check_home_layout.py --home /path/to/home     # a home you name
    python scripts/check_home_layout.py --json                   # machine-readable

Exit status is 1 when the report has misplaced, undeclared, duplicate or shadowed entries --
a name in the wrong place, a name no table accounts for, a relocation whose two copies both
hold data, or a declared name sitting under a category it does not belong to -- and 0
otherwise. Markers, the frozen conflict journal, retired paths, unmanaged entries (``.git``
and friends) and populated legacy paths are reported but never fail: none of them is
Hermes's to fix, and a check that cried wolf over them would be a check nobody ran.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import hermes_constants  # the repo root has to be importable first
import hermes_home_layout as layout
import hermes_home_layout_check as checker

# The one resolver per side, and each is the authority that already owns it: the profile side
# is this process's own home (override, ``HERMES_HOME``, platform default, in that order), the
# data side is the root that holds every profile, and the install side is the tree holding the
# checkout this interpreter was imported from.
_SIDE_HOMES: dict[str, Callable[[], Path]] = {
    layout.PROFILE: hermes_constants.get_hermes_home,
    layout.DATA: hermes_constants.get_default_hermes_root,
    layout.INSTALL: hermes_constants.get_install_root_dir,
}


def resolve_home(side: str) -> Path:
    """The home a real process is running against for *side*.

    One table rather than a branch, because "where is the install root" has exactly one
    answer and this module is not allowed to have a second: ``hermes_constants`` already owns
    it in ``get_install_root_dir()``, which honours ``HERMES_INSTALL_DIR`` and the
    data-root-equals-install-root fallback. Spelling it out here would be a resolver that
    drifts the moment that helper grows an input.
    """
    return _SIDE_HOMES[side]()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--side",
        choices=layout.sides(),
        default=layout.PROFILE,
        help="Which root to check: a profile home (default), the data root, or the install root.",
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
