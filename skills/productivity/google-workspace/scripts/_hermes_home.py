"""Resolve HERMES_HOME for standalone skill scripts.

Skill scripts may run outside the Hermes process (e.g. system Python,
nix env, CI) where ``hermes_constants`` is not importable.  This module
provides the same ``get_hermes_home()``, ``get_hermes_home_path()`` and
``display_hermes_home()`` contracts as ``hermes_constants`` without requiring it
on ``sys.path``.

When ``hermes_constants`` IS available it is used directly so that any
future enhancements (profile resolution, Docker detection, etc.) are
picked up automatically.  The fallback path replicates the core logic
from ``hermes_constants.py`` using only the stdlib.

All scripts under ``google-workspace/scripts/`` should import from here
instead of duplicating the ``HERMES_HOME = Path(os.getenv(...))`` pattern.
"""

from __future__ import annotations

import os
from pathlib import Path

try:
    from hermes_constants import display_hermes_home as display_hermes_home
    from hermes_constants import get_hermes_home as get_hermes_home
    from hermes_constants import get_hermes_home_path as get_hermes_home_path
except (ModuleNotFoundError, ImportError):

    def get_hermes_home() -> Path:
        """Return the Hermes home directory (default: ~/.hermes).

        Mirrors ``hermes_constants.get_hermes_home()``."""
        val = os.environ.get("HERMES_HOME", "").strip()
        return Path(val) if val else Path.home() / ".hermes"

    def get_hermes_home_path(name: str, *, category: str) -> Path:
        """Resolve a home-root entry the contract places under *category*.

        The fallback CANNOT know the contract — ``hermes_home_layout`` is not importable here —
        so it returns the home-root spelling. That is the pre-relocation location, which is the
        only one a script running outside the checkout can have any claim to; inside Hermes the
        real resolver answers and keeps a populated root copy winning until its home migrates.
        """
        return get_hermes_home() / name

    def display_hermes_home() -> str:
        """Return a user-friendly ``~/``-shortened display string.

        Mirrors ``hermes_constants.display_hermes_home()``."""
        home = get_hermes_home()
        try:
            return "~/" + home.relative_to(Path.home()).as_posix()
        except ValueError:
            return str(home)


def ensure_parent(path: Path) -> Path:
    """Create the parent directory of a file a script here writes, and return the path.

    ``platforms/`` is a LAZY profile category the layout migration never scaffolds, so a script
    writing a store the contract relocated there owns the mkdir. Stdlib-only on purpose: these
    scripts also run outside the checkout, where the home itself may not exist yet.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    return path
