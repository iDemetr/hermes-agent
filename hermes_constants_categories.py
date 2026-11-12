"""Name-based resolvers for the first two levels of the profile home (TD-21).

``hermes_constants`` is the facade readers import; this sibling owns the two levels between a
home-root *entry* (:func:`hermes_constants.get_hermes_home_path`) and a second-level *name*
(:func:`hermes_constants.get_hermes_deep_path`): the category itself (``<home>/logs``) and a
published grouping inside one (``<home>/cache/models``).

Why a sibling: the facade is under a 2000-line ratchet, and the resolvers are behaviour, not
public-name plumbing. The facade re-exports both names, so a reader still imports
``hermes_constants`` and the contract keeps one vocabulary.

The facade is imported inside each function: a module-level import would be a cycle, and this
module is loaded from the facade's own import list.
"""

from __future__ import annotations

from pathlib import Path


def get_hermes_category_path(category: str, *, home: Path | None = None) -> Path:
    """Resolve a first-level directory of the profile home by NAME, never by spelling it.

    This is the level below :func:`hermes_constants.get_hermes_home_path`'s entries and above
    :func:`hermes_constants.get_hermes_deep_path`'s second-level names: ``<home>/logs``,
    ``<home>/skills``, ``<home>/state``. A reader that writes ``get_hermes_home() / "logs"`` is
    asserting the placement itself, so relocating the category becomes a sweep of every reader
    — the exact failure the contract exists to prevent, one level up from where it was fixed.

    A category that a placement row moves (its :class:`Category` row is deleted and a
    :data:`hermes_home_layout.PROFILE_ROOT_ENTRIES` row names its destination) resolves to
    that destination, with the same "a populated legacy root copy wins" rule as
    :func:`hermes_constants.get_hermes_home_path`: a home whose migration has not run yet must
    keep serving the directory it has. So "move a category" is a table edit and zero reader
    edits.

    Raises ``KeyError`` for a name the profile side neither declares as a category nor places:
    a pinned identity file (``config.yaml``) and a data/install-side name are not categories,
    and answering a home-root guess would hide the drift this resolver exists to expose.
    """
    import hermes_home_layout as home_layout
    from hermes_constants import _legacy_path_has_content, get_hermes_home

    base = home or get_hermes_home()
    if home_layout.is_category(home_layout.PROFILE, category):
        return base / category
    resolved = home_layout.classify(home_layout.PROFILE, category)
    if resolved is None or resolved[0] == "identity" or resolved[0] == category:
        raise KeyError(
            f"{category!r} is not a declared first-level directory of the profile home. "
            f"Declare it as a Category in hermes_home_layout.PROFILE_CATEGORIES, or as a "
            f"relocation row in PROFILE_ROOT_ENTRIES if a category moved under another one, "
            f"before resolving it here."
        )
    legacy = base / category
    return legacy if _legacy_path_has_content(legacy) else base / resolved[1]


def get_hermes_subcategory_path(name: str, *, home: Path | None = None) -> Path:
    """Resolve a declared SECOND-LEVEL grouping (``cache/models``) by its own name.

    A subgroup exists because a published layout lives inside a category, so both the
    directory and its members are named by the contract
    (:data:`hermes_home_layout_deep._SUBCATEGORIES`). A reader that joins
    ``home / "cache" / "models"`` knows two table rows and would have to be found again when
    either moves; this takes the published name and returns the directory.

    There is no legacy-root fallback, and that is not an omission: a grouping's directory
    never existed before the grouping did — what moved was the individual files loose in the
    parent category, and each of those keeps its own root-entry row and its own resolver.
    Raises ``KeyError`` for an undeclared name, including a plain category: the two levels
    have different tables and different answers, and guessing one from the other is how a
    second spelling starts.
    """
    import hermes_home_layout as home_layout
    import hermes_home_layout_deep as home_layout_deep
    from hermes_constants import get_hermes_home

    base = home or get_hermes_home()
    for subcategory in home_layout_deep.subcategories(home_layout.PROFILE):
        if subcategory.name == name:
            return base / name
    raise KeyError(
        f"{name!r} is not a declared second-level grouping of the profile home. Declare it in "
        f"hermes_home_layout_deep._SUBCATEGORIES before resolving it here."
    )
