"""Remove a Hermes home tree without ever following a link out of it.

A profile home may hold a category directory that is a LINK rather than a tree of its own. The
convention the operator uses is that ``lsp`` and ``pets`` hold only downloaded assets, carry no
per-profile configuration, and are therefore shared across profiles at
``<data root>/shared/<category>`` — on Windows a directory JUNCTION per profile. Nothing about
that is exotic: it is a declaration about where a category's bytes live, not a second layout.

It is fatal only for the code that DELETES. ``shutil.rmtree`` refuses a POSIX symlink and
follows a Windows junction, so a profile delete, a data wipe or an uninstall that recursed into
one would delete the shared tree for every profile at once — five redundant downloads re-fetched,
and the profiles that had not been touched losing their assets too. The whole hazard is that it
is a routine maintenance operation doing it, and that nothing fails until the assets are gone.

:func:`remove_tree_unless_link` is the one decision every such site asks: is this entry a reparse
point or a symlink — and therefore unlink the ENTRY rather than recurse into it.

Why ``Path.is_symlink()`` is not enough
----------------------------------------
A junction is a filesystem REPARSE POINT, not a symbolic link, and before Python 3.12 nothing in
``pathlib`` reported it: ``Path.is_junction`` did not exist, and ``Path.is_symlink()``/``lstat()``
answer "no" for a mount-point reparse point on the versions this tree still supports. So the one
predicate that looked like it did the job quietly did not, and the failure it leaves is the worst
kind — the delete succeeds, reports success, and the damage is somewhere else. The reparse tag is
what actually distinguishes them, and that is what
:func:`pm.filesystem.is_junction` reads (``st_reparse_tag == IO_REPARSE_TAG_MOUNT_POINT``). It is
the repo's existing junction authority — ``hermes_cli.data_cleanup`` already guards with it, and
``hermes_home_layout_check._is_junction`` is its ``os.DirEntry`` twin for the validator's
never-resolve-a-link walk. This module asks it rather than adding a fourth way to spell it.

Both branches matter and they are not the same call: a POSIX symlink is ``unlink``ed, while a
Windows junction is a directory entry that ``rmdir`` removes *without* descending (``unlink``
raises ``PermissionError`` on a directory). A file goes through ``unlink`` either way.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from pm.filesystem import is_junction


def is_reparse_point(path: Path) -> bool:
    """True when *path* is a symlink or a Windows junction — a link to a tree that lives
    somewhere else, and therefore an entry to remove rather than a tree to recurse into.

    Both answers, because ``is_symlink()`` alone misses the one that matters on Windows; see
    this module's docstring. A missing *path* is not a reparse point: nothing is there to
    follow, and a removal of nothing is a no-op rather than a refusal.
    """
    if path.is_symlink():
        return True
    try:
        return is_junction(path)
    except OSError:
        return False


def remove_tree_unless_link(path: Path, *, ignore_errors: bool = False, **rmtree_kwargs) -> None:
    """Remove *path*. A symlink or junction is UNLINKED; anything else is ``rmtree``\\ d.

    The one helper every site that deletes a profile home or a category directory asks, so
    "never recurse into a link" is a rule with a single implementation rather than a comment
    repeated at each of them — which is what it was, and which is how the next site would have
    got it wrong.

    ``ignore_errors`` keeps ``shutil.rmtree``'s own meaning (best-effort sweep of a staging
    directory Hermes just built) and is not honoured for a link: a link that cannot be removed
    is a permission problem worth raising on, not one to swallow, and there is nothing to sweep
    either way. ``**rmtree_kwargs`` passes a caller's ``onexc``/``onerror`` handler straight
    through, so a site with a read-only-directory recovery keeps it and still gets the link
    branch — the recovery handler is for the tree, and a link has no tree to recover.
    """
    if path.is_symlink():
        path.unlink()
        return
    try:
        junction = is_junction(path)
    except OSError:
        junction = False
    if junction:
        # A directory reparse point: rmdir removes the ENTRY and leaves the target tree alone,
        # which is the entire point. unlink() raises PermissionError on a directory on Windows.
        path.rmdir()
        return
    shutil.rmtree(path, ignore_errors=ignore_errors, **rmtree_kwargs)
