"""Which daemon a named-profile client must start when nothing serves its home.

A ``<root>/profiles/<name>`` home that the default multiplexer serves has no daemon of its own.
When the multiplexer is down (restart, update, crash) the profile looks ``absent`` and the ensure
loop would spawn a per-profile gateway for it — a second owner that answers this client and then
blocks the multiplexer's next all-or-nothing reserve (``Cannot reserve gateway profiles``). The
client must start the multiplexer instead, so the start target is decided here from the same facts
the multiplexer boots on (``gateway_multiplex_mode.host_serves_named_profile``): a profile's own
``gateway.standalone: true``, the default profile's explicit ``true``, or — when the flag is unset or
the retired ``false`` that boot settles like unset — the served set the last multiplexer recorded in
the root's ``gateway_state.json`` (a standalone default gateway clears it).
"""
from __future__ import annotations

from pathlib import Path


def multiplexer_root_for(home: Path) -> Path | None:
    """Default root that may multiplex *home*, when *home* is a named profile under it."""
    from hermes_constants import named_profile_home
    if named_profile_home(home) is None:
        return None
    root = home.parent.parent
    return root if root != home else None


def default_gateway_home_for(home: Path) -> Path | None:
    """The home the install's default gateway publishes its runtime identity under, for a named
    profile *home*.

    The default gateway of a migrated install runs as the root's DEFAULT profile, so its control
    pipe, its lock and its runtime record live under ``<root>/profiles/default`` — the root itself
    holds no gateway runtime state. A root without a live default profile (a pre-move monolith,
    Docker's ``/opt/data``) keeps its own home, and a home that is not a named profile under a root
    has no default gateway at all.
    """
    root = multiplexer_root_for(home)
    if root is None:
        return None
    from hermes_constants import default_profile_home_for_root
    return default_profile_home_for_root(root)


def implied_host_root(home: Path) -> Path | None:
    """The root whose gateway must serve named profile *home* when nothing records a verdict.

    ``hermes gateway run`` refuses a ``profiles/<name>`` home a gateway of its own unless it authored
    ``gateway.standalone: true`` (or passes ``--force``); the retired ``multiplex_profiles: false``
    no longer opts out, so only a standalone profile keeps its own daemon.
    """
    root = multiplexer_root_for(home)
    if root is None:
        return None
    from hermes_cli.gateway_multiplex_mode import host_serves_named_profile
    return None if host_serves_named_profile(root, home) is False else root


def multiplexer_serves_home(home: Path) -> Path | None:
    """The default gateway's home (possibly stopped) that serves *home*, else None.

    ``hermes_cli.gateway.named_profile_served_by_running_multiplexer`` answers the live question;
    this is its offline twin for the moment no gateway runs, deciding from the boot policy
    (:func:`hermes_cli.gateway_multiplex_mode.host_serves_named_profile`): a standalone secondary is
    never served, an explicit ``true`` serves the rest, and an unset or retired ``false`` flag falls
    back to the ``served_profiles`` the last multiplexer recorded. No evidence keeps it unanswered.
    """
    gateway_home = default_gateway_home_for(home)
    if gateway_home is None:
        return None
    from hermes_cli.gateway_multiplex_mode import host_serves_named_profile
    verdict = host_serves_named_profile(gateway_home, home)
    if verdict is not None:
        return gateway_home if verdict else None
    from gateway.status import read_runtime_status
    from hermes_cli.profiles import normalize_profile_name
    from hermes_constants import get_hermes_home_path
    # Asked for by name, like every other reader: a root join answers the spelling
    # the migration moved out. This home is the multiplexer's own home.
    served = (
        read_runtime_status(
            get_hermes_home_path("gateway_state.json", category="state", home=gateway_home)
        )
        or {}
    ).get("served_profiles")
    if not isinstance(served, list):
        return None
    names = {normalize_profile_name(str(p)) for p in served if p}
    return gateway_home if normalize_profile_name(home.name) in names else None
