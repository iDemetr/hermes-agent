"""Local-patch marker for the post-update fleet convergence (``update_cmd_fleet`` sibling).

An install that carries local patches is NOT a stock Hermes tree. The multiplexer
auto-migration that ``hermes update`` runs at the very end of a successful update
(``update_cmd_fleet._verify_fleet_after_update``) folds per-profile gateways onto ONE host
gateway: it installs, starts and rewires services from the code that was just pulled. On a
fork whose local patches are not in place yet, that freshly started default gateway is
UNPATCHED - it does not know where the default profile lives - and it re-creates the
pre-move layout (config/``state.db``/``sessions``/``skills``) in the data root.

The marker is one file in the data root, written and refreshed by the ``hermes-safe-update``
skill (it re-asserts it on every preflight, so deleting it cannot silently disarm the
deferral). Its presence is the ONLY input: a marker-less install keeps stock behaviour, which
keeps every upstream test of the update pipeline honest (this sibling is a no-op for them).

Scope: this defers the fleet CONVERGENCE only. Code swap, dependency sync and the fleet
RESTART are untouched - the skill stops the gateway before the update and starts it again
after the patches are restored, which is where the migration belongs.
"""

from __future__ import annotations

from pathlib import Path

#: Marker file name, read at BOTH the install root and the active profile home. The profile-side
#: copy is contract-placed (``state/``); the install-root copy is machine-level and out of the
#: profile contract, so it keeps the root spelling.
MARKER_NAME = "local-patches.stamp"

#: Reason recorded in the update receipt when the deferral fires.
RECEIPT_STEP = "multiplex_auto_migration"

#: One-liner shown in the update output (the operator has to know it was deferred).
DEFERRED_HINT = (
    "  → Multiplex auto-migration deferred: this install carries local patches "
    "(restore them, then run `hermes gateway migrate --multiplex`)."
)


def marker_path(home: str | Path | None = None) -> Path:
    """Where the marker lives for *home* (the active profile home by default)."""
    from hermes_constants import get_hermes_home_path

    return get_hermes_home_path(MARKER_NAME, category="state", home=Path(home) if home is not None else None)


def root_marker_path() -> Path:
    """Marker path at the install ROOT (machine-level, survives profile-home moves)."""
    from hermes_constants import get_default_hermes_root

    return Path(get_default_hermes_root()) / MARKER_NAME


def local_patches_present() -> bool:
    """True when this install declares local patches (marker at the root or the active home).

    Never raises: a probe failure means "no evidence of local patches", i.e. stock behaviour.
    """
    for path in (root_marker_path(), marker_path()):
        try:
            if path.is_file():
                return True
        except OSError:
            continue
    return False


def write_marker(note: str = "") -> Path:
    """(Re)create the marker at the install ROOT and the active home; returns the root path.

    Best-effort by design: a home that cannot be written (read-only profile) still gets the
    root marker, which is the one the guard reads first.
    """

    stamp = note.strip() or "local patches present; hermes update defers multiplex auto-migration"
    written: Path | None = None
    for path in (root_marker_path(), marker_path()):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(stamp + "\n", encoding="utf-8")
            written = written or path
        except OSError:
            continue
    return written or root_marker_path()
