"""Machine-specific state excluded from portable home transfers."""
from __future__ import annotations

import hermes_home_layout as layout


# Dependency generations, downloaded tools, and partial transfers belong to this machine.
PM_RUNTIME_ROOT_DIRS = frozenset({"installs", "tools", "cache"})


def profile_root_entry(parts: tuple[str, ...]) -> str | None:
    """Locate a home-root entry without excluding same-named skill/plugin data."""
    if len(parts) >= 3 and parts[0] == "profiles":
        return parts[2]
    return parts[0] if parts else None


def contract_relpaths(name: str, *, side: str = layout.PROFILE) -> tuple[str, ...]:
    """Every home-relative path *name* can live at: its contract destination, then its root spelling.

    Returns the contract's destination FIRST and the pre-relocation root spelling second, and it
    returns BOTH rather than one. A snapshot, a clone strip and an export exclude list all run
    against homes at both stages of a relocation — the pass that moves the data has not run on an
    upgraded install until it has, and it can lag by one start. A list that carried only the new
    spelling would quietly stop covering the old one, and a backup that does not snapshot the live
    location is silent data loss; a list that carries both costs one skipped entry, because every
    consumer of these lists already skips a path that is not there.

    The destination is read from ``hermes_home_layout`` rather than written here, which is the whole
    point: a relocation is a one-line table edit and the transfer lists follow it. A name the
    contract does not place (``config.yaml``, or a name no table accounts for) comes back as itself.
    """
    resolved = layout.classify(side, name)
    if resolved is None or resolved[1] == name:
        return (name,)
    return (resolved[1], name)
