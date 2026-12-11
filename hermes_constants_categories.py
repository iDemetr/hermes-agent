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

    return _category_dir(category, side=home_layout.PROFILE, home=home)


def _category_dir(name: str, *, side: str, home: Path | None) -> Path:
    """Where the first-level *name* of *side* lives -- the one ladder every level below shares.

    *name* is the row's own NAME (``logs``), not its location: a moved category is a home-root
    entry row whose source is that name, so asking by name is what keeps the "a populated legacy
    copy wins" rule working while a home's migration has not run (D9). The registry answers both
    shapes, and answering from ONE index is the whole point -- a category and everything placed
    under it cannot disagree about the directory.
    """
    import hermes_home_layout_entities as entities
    from hermes_constants import _legacy_path_has_content

    base = Path(home) if home is not None else _side_root(side)
    row = entities.placement_by_location(name, side=side)
    if row is None or row.kind not in (entities.KIND_CATEGORY, entities.KIND_CONTAINER):
        row = entities.placement_by_source(name, side=side)
    # A CONTAINER is a category that is also declared at a second level (D16): the level-1 row
    # owns the id, so for "where is this first-level directory" it answers like a category.
    if row is None or row.kind not in (
        entities.KIND_CATEGORY,
        entities.KIND_CONTAINER,
        entities.KIND_ENTRY,
    ):
        raise KeyError(
            f"{name!r} is not a declared first-level directory of the {side} home. Declare it as "
            f"a Category, or as a relocation row in the side's root-entry table if a category "
            f"moved under another one, before resolving it here."
        )
    if row.kind in (entities.KIND_CATEGORY, entities.KIND_CONTAINER):
        return base / row.location
    legacy = base / name
    return legacy if _legacy_path_has_content(legacy) else base / row.location


def get_hermes_path(entity: str, *, home: Path | None = None, side: str | None = None) -> Path:
    """Resolve a placed artifact by its flat ENTITY name (TD-20).

    One question for every level -- a category (``logs``), a home-root entry (``state_db``), a
    subgroup (``models``) or a second-level name (``cron_jobs``) -- so a reader never has to know
    WHICH table to ask, and never spells a location. ``location`` is the only field a move edits,
    which is what makes a rename a table edit rather than a reader sweep (P30).

    An ``entry`` keeps the root-copy-wins rule and the per-store ladders of D11 (``state.db``,
    ``auth.json``, ``.env`` still go through their own resolvers), because this is a NAME lookup,
    not a second placement mechanism. A category and a subtree/container resolve to a DIRECTORY:
    its members are generated by the owner and are joined by the caller
    (``get_hermes_path("cron_output") / f"{job}/{stamp}.md"``).

    ``side``/``home`` are load-bearing, not decoration: every profile has its own ``state_db`` and
    ``memory_store``, so "one entity = one path" holds per (side, home) only.
    """
    import hermes_home_layout as home_layout
    import hermes_home_layout_entities as entities
    from hermes_constants import (get_data_root_path, get_default_hermes_root, get_hermes_home,
                                  get_hermes_home_path, get_install_root_dir)

    row = entities.placement(entity, side=side)
    if row.kind == entities.KIND_ENTRY:
        if "/" not in row.location:
            # The contract spells "this entry never left the side root" as the entry's own name
            # (``google_chat_user_token.json`` -> ``google_chat_user_token.json``): there is no
            # category, so the per-store ladder has nothing to decide and the root IS the
            # placement. Asking the entry resolver instead would name a category that does not
            # exist, which is how this branch used to fail.
            return (Path(home) if home is not None else _side_root(row.side)) / row.location
        category = row.location.split("/", 1)[0]
        if row.side == home_layout.PROFILE:
            return get_hermes_home_path(row.source, category=category, home=home)
        if row.side == home_layout.DATA:
            return get_data_root_path(row.source, category=category, root=home)
        return (Path(home) if home is not None else _side_root(row.side)) / row.location
    # Every remaining kind is "a directory, then a location below it": a category is its own
    # directory, a grouping is one level inside a category, and a file/subtree/container is the
    # rest of the row's location. The category half comes from the SAME ladder a category row
    # gets, so a moved category carries everything under it -- the composition that
    # ``get_hermes_deep_path`` used to skip by returning ``home / path``.
    category, _, rest = row.location.partition("/")
    rest = rest[:-1].rstrip("/") if rest.endswith("*") else rest
    directory = _category_dir(category, side=row.side, home=home)
    return directory / rest if rest else directory


def _side_root(side: str) -> Path:
    import hermes_home_layout as home_layout
    from hermes_constants import get_default_hermes_root, get_install_root_dir

    if side == home_layout.DATA:
        return get_default_hermes_root()
    if side == home_layout.INSTALL:
        return get_install_root_dir()
    from hermes_constants import get_hermes_home

    return get_hermes_home()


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
    import hermes_home_layout_entities as entities

    row = entities.placement_by_location(
        name, side=home_layout.PROFILE, kinds=(entities.KIND_SUBCATEGORY,)
    )
    if row is None:
        raise KeyError(
            f"{name!r} is not a declared second-level grouping of the profile home. Declare it in "
            f"hermes_home_layout_deep._SUBCATEGORIES before resolving it here."
        )
    return get_hermes_path(row.entity, home=home, side=home_layout.PROFILE)
