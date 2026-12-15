#!/usr/bin/env python3
"""Report what a Hermes home's root holds that the layout contract does not account for.

Exit 1 on a misplaced, undeclared, duplicate or shadowed entry, else 0; markers, retired
paths, unmanaged entries and populated legacy paths are reported but never fail.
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

_SIDE_HOMES: dict[str, Callable[[], Path]] = {
    layout.PROFILE: hermes_constants.get_hermes_home,
    layout.DATA: hermes_constants.get_default_hermes_root,
    layout.INSTALL: hermes_constants.get_install_root_dir,
}


def resolve_home(side: str) -> Path:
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
