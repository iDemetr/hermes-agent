"""Thin checkout adapter over the migration package's journal gate.

The repository lives under ``<install root>/tools/hermes-layout-migration``;
this module only loads it explicitly (``python -I`` ignores ``PYTHONPATH``)
and exposes the small surface the update pipeline and core routes need.  No
migration logic lives in the checkout.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

UPDATE_WINDOW_ENV = "HERMES_LAYOUT_UPDATE_WINDOW"


class LayoutRouteRefused(RuntimeError):
    """A core path tried to move or seed a layout without a verified journal."""


def _gate():
    from hermes_constants import get_install_root_dir

    repo = Path(get_install_root_dir()) / "tools" / "hermes-layout-migration"
    spec = importlib.util.spec_from_file_location(
        "hermes_layout_migration_bootstrap", repo / "bootstrap.py"
    )
    bootstrap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bootstrap)
    bootstrap.install_package()
    from hermes_layout_migration import gate

    return gate


def enter_update_window() -> None:
    """Mark this process and its children as the update migration window."""
    os.environ[UPDATE_WINDOW_ENV] = "1"


def in_update_window() -> bool:
    return os.environ.get(UPDATE_WINDOW_ENV) == "1"


def run_update_gate_for_process() -> dict:
    """Run the journal gate for the current install/data roots."""
    from hermes_constants import get_default_hermes_root, get_install_root_dir

    enter_update_window()
    return _gate().run_update_gate(
        Path(get_install_root_dir()),
        Path(get_default_hermes_root()),
    )


def verified_layout_transaction():
    """Latest verified journal transaction for the current roots, if any."""
    from hermes_constants import get_default_hermes_root, get_install_root_dir

    gate = _gate()
    data = Path(get_default_hermes_root())
    install = Path(get_install_root_dir())
    roots = gate.current_roots(data, install)
    journal = gate.default_journal_dir(data, roots)
    return gate.verified_transaction_for_roots(roots, journal)


def require_verified_layout(where: str):
    """No-op when a verified journal transaction covers the current roots."""
    record = verified_layout_transaction()
    if record is None:
        raise LayoutRouteRefused(
            f"{where}: refused, the journal holds no verified layout migration "
            "transaction for the current roots"
        )
    return record


def allow_early_layout_write(where: str) -> bool:
    """Whether an early skeleton/SOUL or pairing write may run.

    Outside the update window the historical behavior is preserved.  Inside
    the update window the write is a no-op when the journal is verified and
    refuses when it is not, so no early write escapes the migration order.
    """
    if not in_update_window():
        return True
    require_verified_layout(where)
    return False
