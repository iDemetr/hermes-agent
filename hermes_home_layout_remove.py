"""Remove a Hermes home tree without ever following a link out of it.

A profile home may hold a category directory that is a LINK: ``lsp`` and ``pets`` are shared
at ``<data root>/shared/<category>``, a Windows junction per profile. ``shutil.rmtree`` follows
a junction, so a profile delete or an uninstall would wipe the shared tree of every profile --
and nothing fails until the assets are gone.

``Path.is_symlink()`` does not see a junction before Python 3.12; the reparse tag, which is
what :func:`pm.filesystem.is_junction` reads, does. A junction is removed with ``rmdir``,
because ``unlink`` raises ``PermissionError`` on a directory.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from pm.filesystem import is_junction


def is_reparse_point(path: Path) -> bool:
    """True when *path* is a symlink or a Windows junction: an entry to remove, not to recurse into.

    A missing *path* is not one: removing nothing is a no-op rather than a refusal.
    """
    if path.is_symlink():
        return True
    try:
        return is_junction(path)
    except OSError:
        return False


def remove_tree_unless_link(path: Path, *, ignore_errors: bool = False, **rmtree_kwargs) -> None:
    """Remove *path*. A symlink or junction is UNLINKED; anything else is ``rmtree``\\ d.

    ``ignore_errors`` is not honoured for a link; ``**rmtree_kwargs`` reaches the tree branch.
    """
    if path.is_symlink():
        path.unlink()
        return
    try:
        junction = is_junction(path)
    except OSError:
        junction = False
    if junction:
        path.rmdir()
        return
    shutil.rmtree(path, ignore_errors=ignore_errors, **rmtree_kwargs)
