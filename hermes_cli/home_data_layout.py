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

    Both spellings are returned because homes exist at both stages of a relocation; destination is
    read from ``hermes_home_layout``; an unplaced name comes back as itself."""
    resolved = layout.classify(side, name)
    if resolved is None or resolved[1] == name:
        return (name,)
    return (resolved[1], name)
