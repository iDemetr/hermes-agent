"""The SECOND level of a Hermes home: the names below a category (TD-13).

A category answers "which directory"; this module answers "what lives inside it". It is split
out of :mod:`hermes_home_layout` because that facade is already over the 2000-line target and
this is the one topical block large enough to offset the growth: the grouping table, the
deep-entry table and the accessors that read both.

Two mechanisms live here, and they are different promises:

* :class:`Subcategory` -- a GROUPING of home-root entries under one published name
  (``cache/models``). Its members are rows that already exist in the placement table.
* :class:`DeepEntry` -- a name that never sat at the home root, placed directly
  (``cache/banner_snapshot.json`` a FILE, ``cron/output`` a SUBTREE, ``skills/*`` a CONTAINER).

Nothing here writes; this is data plus the pure readers the generator, the validator and the
resolver in ``hermes_constants`` ask. The facade stays the entry point for the first level.
"""

from __future__ import annotations

from dataclasses import dataclass

import hermes_home_layout as layout
from hermes_home_layout import _require_side


@dataclass(frozen=True)
class Subcategory:
    """A named grouping of entries INSIDE one declared category.

    A category is the contract's top-level unit, and it answers "which directory". A
    subcategory answers the second question a path string cannot: "which of the rows that
    land in that directory belong together, and what are they". ``cache/models/`` is the case
    that forced the concept -- it existed as a directory before anything declared it, purely
    because five home-root rows happened to point into it, and the resulting split tracked
    arrival order rather than meaning.

    Deliberately NOT a second placement mechanism. ``entries`` holds home-root entry NAMES,
    never paths, and each of those names already carries its destination in
    :data:`PROFILE_ROOT_ENTRIES`. The two tables therefore answer different questions about
    one fact, and :func:`subcategory_disagreements` is what keeps them answering it about the
    SAME fact -- a row placed inside a declared subcategory that the subcategory does not
    list, or a subcategory listing a row placed somewhere else, is a grouping nobody agreed
    on, which is the state this class exists to end.

    ``name`` is the category-relative path (``cache/models``) and ``parent`` is the declared
    category it must sit inside, kept separately so a typo cannot silently invent a top-level
    directory: the agreement check rejects a subcategory whose parent is not a category of
    this side.
    """

    name: str
    parent: str
    purpose: str
    entries: tuple[str, ...]

# Kinds of :class:`DeepEntry.profile`. The two are different PROMISES, not two spellings of one:
# a FILE is a name some reader asks for and must find, a SUBTREE is a directory whose members
# the owner generates and no reader can name in advance.
DEEP_FILE = "file"
DEEP_SUBTREE = "subtree"


@dataclass(frozen=True)
class DeepEntry:
    """A name the contract places BELOW a category, which is not a home-root entry.

    The placement table answers "where does this home-root name live". It cannot answer for a
    name that never sat at the root -- ``cache/banner_snapshot.json``, the scheduler's
    ``cron/output/<job>/<ts>.md`` -- and those are exactly the names that used to be placed by
    whoever wrote the join. This table is the second level's declaration, and
    :func:`classify_deep` is the one reader.

    ``path`` is category-relative and keeps the full path, so a deep name needs no separate
    category argument and two categories cannot claim one basename by accident. ``kind``:

    * :data:`DEEP_FILE` -- exactly this path, one name a reader resolves. The writer and the
      reader must agree on it, which is the whole reason to declare it.
    * :data:`DEEP_SUBTREE` -- this directory and everything below it belongs to one owner, whose
      member names it generates. A trailing ``/*`` means the CHILD name is generated too
      (``skills/*``: the child is the skill's name, chosen by a user).

    Not a placement table: nothing here is migrated, because nothing here ever lived somewhere
    else. Adding a row is the price of a new second-level name, and that is deliberate -- it is
    the edit that makes "where does this file live" answerable for every file.
    """

    path: str
    kind: str
    purpose: str

# The second-level names the contract places, and the reason each one is placed here rather than
# left to the feature that writes it.
#
# THE POLICY (TD-13), one rule per class. The second level of a home is declared by exactly one
# of four mechanisms, and which one is chosen is a property of the NAME, not of the file:
#
#   1. A GROUPING (``_SUBCATEGORIES``) -- a directory holding a published layout that other code
#      or a person depends on: ``cache/models`` and ``backups/checkpoints``. Its members are
#      home-root rows gathered under one name; the grouping is what makes ``cache/models/`` mean
#      something rather than being a prefix that twelve rows happen to share.
#   2. A FILE (:data:`DEEP_FILE`) -- a single name a reader must find by name. Precedent:
#      ``update_receipts`` (TD-4) is a row, and ``cache/banner_snapshot.json`` is the same shape
#      one category deeper. The forcing function is the resolver: an undeclared name is a
#      ``KeyError`` at the call site, not a silent second spelling.
#   3. A SUBTREE (:data:`DEEP_SUBTREE`) -- a directory one owner scans, whose member names it
#      generates: ``cron/output/<job>/<ts>.md``, ``logs/curator/<stamp>/run.json``,
#      ``cache/scratch`` (a TMPDIR target). The contract places the DIRECTORY and stops; making
#      every generated child a row would be a table that changes on every run.
#   4. A CONTAINER, written as a subtree whose child is generated (``skills/*``, ``plugins/*``,
#      ``profiles/*``) -- the child's name is chosen by a user or the installer, so the contract
#      can declare the directory and can never enumerate the children. This is the honest
#      version of "the feature owns its subtree": the promise is machine-readable, and the gate
#      knows where the contract stops.
#
# What is deliberately NOT declared: the pre-move spellings. ``<profile>/logs/update_receipts``
# (TD-4) is read-only residue, and a row would re-declare the location the migration moved
# away from.
#
# ``hermes_home_layout.PROFILE_ROOT_ENTRIES`` rows are a fifth, older mechanism and stay as
# they are: a deep join whose path a row already declares (``state/state.db``) is the correct
# spelling of a home-root entry, and :func:`classify_deep` accepts it without a second row here.
_DEEP_ENTRIES: dict[str, tuple[DeepEntry, ...]] = {
    layout.PROFILE: (
        # --- cache/ : the one profile category many features share, so level 2 is declared ---
        DeepEntry("cache/banner_snapshot.json", DEEP_FILE,
                  "The startup banner's rendered-tools snapshot (hermes_cli.banner)."),
        DeepEntry("cache/plugin-catalog.json", DEEP_FILE,
                  "The live plugin catalog fetched from the published doc (hermes_cli.plugin_catalog)."),
        DeepEntry("cache/discord_capabilities.json", DEEP_FILE,
                  "The probed Discord capability summary (tools.discord_tool)."),
        DeepEntry("cache/desktop-build-stamp.json", DEEP_FILE,
                  "The desktop build stamp the uninstaller compares (hermes_cli.gui_uninstall)."),
        DeepEntry("cache/worktree_merge_verdicts.json", DEEP_FILE,
                  "Merge verdicts keyed by worktree (hermes_cli.worktree_ops)."),
        DeepEntry("cache/platform-ca-bundle.pem", DEEP_FILE,
                  "The platform CA bundle agent/ssl_verify reads."),
        DeepEntry("cache/.browser_use_default_notice", DEEP_FILE,
                  "The one-time 'browser-use runs with defaults' notice marker."),
        DeepEntry("cache/blocked-scripts", DEEP_SUBTREE,
                  "Quarantined scripts approval denied, one blocked-*.sh per payload."),
        DeepEntry("cache/connectors", DEEP_SUBTREE,
                  "Per-connector portal caches under tools/connectors."),
        DeepEntry("cache/mcp-npx", DEEP_SUBTREE,
                  "The npx package cache MCP servers install into."),
        DeepEntry("cache/pet-gen", DEEP_SUBTREE,
                  "Generated pet assets, one directory per generated pet."),
        DeepEntry("cache/plugin_host", DEEP_SUBTREE,
                  "Per-provider plugin-host profiles (model-providers/ is one child)."),
        DeepEntry("cache/project_skill_scans", DEEP_SUBTREE,
                  "Per-project skill scan results (agent.skill_utils)."),
        DeepEntry("cache/scratch", DEEP_SUBTREE,
                  "The profile's TMPDIR target: tool output in flight, pruned on idle."),
        DeepEntry("cache/terminal-output", DEEP_SUBTREE,
                  "Captured terminal output, one file per command."),
        DeepEntry("cache/wakewords", DEEP_SUBTREE,
                  "Downloaded wake-word models, one file per engine."),
        DeepEntry("cache/whisper.cpp", DEEP_SUBTREE,
                  "The whisper.cpp transcription model tree."),
        # --- the rest: names a reader resolves, or trees one subsystem generates ---
        DeepEntry("cron/jobs.json", DEEP_FILE,
                  "The scheduler's job definitions (cron.jobs), read by curator backups and status."),
        DeepEntry("cron/executions.db", DEEP_FILE,
                  "The execution ledger store (cron.executions)."),
        DeepEntry("cron/.tick.lock", DEEP_FILE,
                  "The scheduler's tick lock, created and unlinked by the running scheduler."),
        DeepEntry("cron/output", DEEP_SUBTREE,
                  "Job output, <job>/<timestamp>.md under gateway delivery."),
        DeepEntry("cron/admissions", DEEP_SUBTREE,
                  "Scheduler admission ledgers, one file per admission kind."),
        DeepEntry("cron/deliveries.db", DEEP_FILE,
                  "The queued-delivery store (cron.delivery_queue), drained per profile by the gateway."),
        DeepEntry("cron/notepad.db", DEEP_FILE,
                  "Per-job durable KV notepad carried across cron wake-ups (cron.notepad)."),
        DeepEntry("cron/suggestions.json", DEEP_FILE,
                  "Pending cron job suggestions (cron.suggestions), reviewed by the agent."),
        DeepEntry("cron/bot_chat_pending", DEEP_SUBTREE,
                  "Parked Bot Chat outputs, one <delivery-id>.json per undelivered record."),
        DeepEntry("memories/MEMORY.md", DEEP_FILE,
                  "The built-in memory store: facts about the environment (tools.memory_tool)."),
        DeepEntry("memories/USER.md", DEEP_FILE,
                  "The built-in user profile store: persona and preferences (tools.memory_tool)."),
        DeepEntry("desktop/interrupted_turns.json", DEEP_FILE,
                  "The interrupted-turn marker tui_gateway.turn_marker keeps across backends."),
        DeepEntry("logs/curator", DEEP_SUBTREE,
                  "Curator run reports, <stamp>/run.json and REPORT.md."),
        DeepEntry("logs/process-output", DEEP_SUBTREE,
                  "Per-process output logs (tools.process_registry_output_log)."),
        DeepEntry("logs/process-results", DEEP_SUBTREE,
                  "Per-process result records (tools.process_registry_results)."),
        DeepEntry("logs/dashboard-auth.log", DEEP_FILE,
                  "The dashboard authentication audit log."),
        DeepEntry("logs/dashboard-restart.log", DEEP_FILE,
                  "The dashboard restart log."),
        DeepEntry("logs/launchd-reload.log", DEEP_FILE,
                  "The launchd reload log."),
        DeepEntry("pastes/pending.json", DEEP_FILE,
                  "Pending pastes awaiting injection (hermes_cli.debug)."),
        DeepEntry("runtime/active_sessions.json", DEEP_FILE,
                  "The active-session registry (hermes_cli.active_sessions)."),
        DeepEntry("runtime/active_sessions.lock", DEEP_FILE,
                  "The lock serialising that registry."),
        DeepEntry("runtime/wake-word.lock", DEEP_FILE,
                  "The wake-word engine's cross-process lock."),
        DeepEntry("sessions/sessions.json", DEEP_FILE,
                  "The session directory index, read by the gateway and the repair tool."),
        DeepEntry("sessions/saved", DEEP_SUBTREE,
                  "Session exports, one file per export."),
        DeepEntry("state/rich_sent_index.json", DEEP_FILE,
                  "The rich-send dedup index (gateway.rich_sent_store)."),
        DeepEntry("platforms/pairing", DEEP_SUBTREE,
                  "Per-platform pairing stores."),
        # --- containers: the child's name is not Hermes's to choose ---
        DeepEntry("skills/*", DEEP_SUBTREE,
                  "Skill trees: the child is the skill's name, chosen by a user or the curator."),
        DeepEntry("plugins/*", DEEP_SUBTREE,
                  "Plugin install trees: the child is the plugin's name."),
        DeepEntry("scripts/*", DEEP_SUBTREE,
                  "User scripts such as scripts/whatsapp-bridge/: the child is the script's name."),
        DeepEntry("workspace/*", DEEP_SUBTREE,
                  "User-authored project trees (plugins/google_meet writes workspace/meetings/)."),
        DeepEntry("lsp/*", DEEP_SUBTREE,
                  "The language-server install tree: the child is the server the catalog names."),
        DeepEntry(".curator_backups/*", DEEP_SUBTREE,
                  "Content-addressed skill blobs: the child is a digest."),
    ),
    layout.DATA: (
        DeepEntry("logs/update.log", DEEP_FILE,
                  "The update's tee log when stdout carries no log stream (hermes_cli.update_cmd)."),
        DeepEntry("kanban/boards", DEEP_SUBTREE,
                  "One directory per kanban board, each holding its own kanban.db."),
        DeepEntry("runtimes/llamacpp", DEEP_SUBTREE,
                  "Machine-scoped llama.cpp presets and server state."),
        DeepEntry("profiles/*", DEEP_SUBTREE,
                  "Profile homes: the child is the profile's name, chosen by the user."),
    ),
    layout.INSTALL: (
        DeepEntry("bin/*", DEEP_SUBTREE,
                  "Launcher shims the installer publishes; the child is the command name."),
        DeepEntry("cache/partials", DEEP_SUBTREE,
                  "Partial downloads the update pipeline resumes."),
        DeepEntry("cache/uv", DEEP_SUBTREE,
                  "PM's uv cache, seeded from the shipped payload."),
        DeepEntry(".agents/*", DEEP_SUBTREE,
                  "Hermes's own agent directory: skills and plugins a person writes."),
        DeepEntry("hermes-agent/*", DEEP_SUBTREE,
                  "The checkout owns its contents; the layout places the checkout, nothing inside."),
    ),
}

# The second-level groupings, and the one that is currently declared.
#
# ``cache/models`` holds the FETCHED PROVIDER CATALOGS and the capability metadata derived
# from them: which models a provider offers, how long their context is, and what they can do.
# That is the line, and it is worth stating because two model-shaped files sit on the other
# side of it on purpose. ``local_endpoint_probes.json`` answers "was this base_url reachable
# at time T" and ``image_token_costs.json`` answers "what did this model@host actually charge
# per image" -- both are MEASUREMENTS this process learned locally, keyed by endpoint, and
# neither is a catalog the provider published. They are declared in
# :data:`PROFILE_ROOT_ENTRIES` as loose ``cache/`` entries for the same reason, and moving
# them would make the grouping a directory of things that sort of resemble models.
_SUBCATEGORIES: dict[str, tuple[Subcategory, ...]] = {
    layout.PROFILE: (
        Subcategory(
            "cache/models",
            "cache",
            "Fetched provider model catalogs and the capability metadata derived from them: "
            "which models a provider offers, their context lengths, and what they can do.",
            (
                # The five that were already here, each because it was a home-root entry that
                # got a row pointing into a directory this contract had not declared.
                "models_dev_cache.json", "models_dev_cache.etag",
                "provider_models_cache.json", "ollama_cloud_models_cache.json",
                "context_length_cache.yaml",
                # The seven that were loose in ``cache/`` and are the reason this exists:
                # 368 KB of OpenRouter metadata, 176 KB of per-endpoint metadata, 50 KB of
                # reasoning caps, 16 KB of portal recommendations, 10 KB of the catalog
                # manifest, 3 KB of the curated OpenRouter list, and the router provider's
                # own catalog, which is not on any disk this was written against.
                "openrouter_model_metadata.json", "endpoint_model_metadata.json",
                "reasoning_caps.json", "nous_recommended_cache.json",
                "model_catalog.json", "openrouter_curated_catalog.json",
                "router_catalog.json",
            ),
        ),
        # ``checkpoints`` was a top-level category until it merged into ``backups``. Unlike
        # ``cache/models`` there was never a loose-in-the-parent shape to gather -- the whole
        # store arrived as one directory at the home root and moved as a unit -- so nothing
        # here is a second-pass relocation and no entry in :data:`PROFILE_ROOT_ENTRIES' sibling
        # subcategory pass has any work to do. It is declared anyway, and that is the point: the
        # destination is a git object store inside a directory of recoverable copies, and an
        # operator who lists ``backups/`` has to be able to learn which entry is the live
        # shadow store they are being asked to delete rather than a pre-update archive they
        # could restore. Naming it also makes it visible to the contract page and to the
        # validator, which a literal ``"backups/checkpoints"`` inside a placement row would not
        # be -- the grouping would be real on disk and absent from the contract.
        Subcategory(
            "backups/checkpoints",
            "backups",
            "The /rollback shadow store: one git object database deduplicated across every "
            "working directory this profile has snapshotted (refs/hermes/<hash16> per project, "
            "store/ the shared git internals, .last_prune the auto-prune marker). A checkpoint "
            "is a copy kept so an earlier turn can be recovered, which is what backups/ is for; "
            "it is the LARGEST tree in a real profile, and the one whose size is why "
            "'hermes checkpoints prune' exists.",
            ("checkpoints",),
        ),
    ),
    # The data root's ``models/`` is the DOWNLOADED WEIGHTS, which is a different thing from
    # the profile side's catalog cache and is why the two roots do not share this name. Nothing
    # below the data root is a second-level grouping today; the table is here so the first one
    # is declared rather than discovered.
    layout.DATA: (),
    # The install root's ``cache/`` and ``tools/`` are PARTIAL DOWNLOADS and the runtimes the
    # install fetched for itself -- a third and fourth meaning, and the reason two roots already
    # disagreeing about one name is a reason to declare rather than infer. Nothing below the
    # install root is a second-level grouping today either; the table is here so the first one is
    # declared rather than discovered.
    layout.INSTALL: (),
}

def subcategories(side: str) -> tuple[Subcategory, ...]:
    """The declared second-level groupings of *side*, in declaration order."""
    _require_side(side)
    return _SUBCATEGORIES[side]


def classify_subcategory(side: str, name: str) -> Subcategory | None:
    """The subcategory that OWNS home-root entry *name*, or ``None``.

    Keyed on the home-root NAME, not on the destination: ``models_dev_cache.json`` is owned
    by ``cache/models`` even though its row places it at a renamed ``models_dev.json``, and
    answering the other way round would make a renamed entry the one entry in a grouping that
    belongs to nothing.
    """
    _require_side(side)
    for subcategory in _SUBCATEGORIES[side]:
        if name in subcategory.entries:
            return subcategory
    return None


def subcategory_disagreements(side: str) -> tuple[str, ...]:
    """Where :data:`_SUBCATEGORIES` and :data:`_ROOT_ENTRIES` disagree about one entry.

    Both directions, because they are one defect: a second-level grouping that exists in one
    table and not the other is a grouping nobody has actually agreed on, and the path strings
    still render and the validator still passes. The specific cases are a subcategory whose
    ``parent`` is not a category of this side (a typo that would invent a top-level
    directory), a subcategory listing a name that is not a home-root entry, a subcategory
    listing a name placed somewhere else, one name claimed by two subcategories, and a row
    placed inside a declared subcategory that the subcategory does not list.

    Read by the contract generator, which refuses to render a page over a grouping that does
    not hold. It is a statement about the TABLES, not about a home, so the validator does not
    report it: a table defect is fixed here, and a home is fixed by the migration.
    """
    _require_side(side)
    placements = layout.root_entries(side)
    problems: list[str] = []
    owner: dict[str, str] = {}
    for subcategory in _SUBCATEGORIES[side]:
        if not layout.is_category(side, subcategory.parent) or subcategory.name.split("/", 1)[0] != subcategory.parent:
            problems.append(
                f"{subcategory.name!r} names parent {subcategory.parent!r}, which is not a declared "
                f"{side} category"
            )
        for name in subcategory.entries:
            if name in owner:
                problems.append(
                    f"{name!r} is claimed by both {owner[name]!r} and {subcategory.name!r}"
                )
                continue
            owner[name] = subcategory.name
            target = placements.get(name)
            if target is None:
                problems.append(f"{subcategory.name} lists {name!r}, which is not a {side} home-root entry")
            elif not (target == subcategory.name or target.startswith(subcategory.name + "/")):
                problems.append(
                    f"{name!r} is placed at {target!r}, which is not inside {subcategory.name!r}"
                )
    for name, target in placements.items():
        for subcategory in _SUBCATEGORIES[side]:
            if (target == subcategory.name or target.startswith(subcategory.name + "/")) \
                    and name not in subcategory.entries:
                problems.append(
                    f"{name!r} is placed at {target!r}, but {subcategory.name} does not list it"
                )
    return tuple(problems)

def deep_entries(side: str) -> tuple[DeepEntry, ...]:
    """The declared second-level names of *side*, in declaration order."""
    _require_side(side)
    return _DEEP_ENTRIES[side]


def _deep_subtree_matches(pattern: str, candidate: str) -> bool:
    """Whether the two-segment *candidate* is the subtree *pattern* or sits inside it.

    ``candidate`` is always ``<category>/<second segment>``, so a non-wildcard pattern matches
    when it is that path or a deeper prefix of it, and a ``.../*`` pattern matches when its
    parent is the candidate's category: the child name is the generated one.
    """
    if pattern.endswith("/*"):
        return candidate.split("/", 1)[0] == pattern[:-2]
    return candidate == pattern or candidate.startswith(pattern + "/")


def classify_deep(side: str, path: str) -> str | None:
    """Which table declares the category-relative *path* at level 2, or ``None``.

    The one question the second level has to answer: *path* is ``<category>/<segment>[/...]``,
    and this says whether the contract places it. Returns the declaring mechanism (``category``,
    ``subcategory``, ``deep-file``, ``deep-subtree``, ``entry`` for a home-root row's
    destination) or ``None`` for a name nothing declared.

    Only the first two segments are judged. A declared subtree owns everything below it, and a
    declared file is judged as a whole path, so a deeper join is answered by the entry that owns
    its second segment -- which is the promise each entry kind actually makes.
    """
    _require_side(side)
    parts = [part for part in path.strip("/").split("/") if part]
    if not parts:
        return None
    if len(parts) == 1:
        return "category" if layout.is_category(side, parts[0]) else None
    if not layout.is_category(side, parts[0]):
        return None
    candidate = f"{parts[0]}/{parts[1]}"
    for subcategory in _SUBCATEGORIES[side]:
        if subcategory.name == candidate:
            return "subcategory"
    for entry in _DEEP_ENTRIES[side]:
        if entry.kind == DEEP_FILE:
            if entry.path == "/".join(parts):
                return "deep-file"
        elif _deep_subtree_matches(entry.path, candidate):
            return "deep-subtree"
    for target in layout.root_entries(side).values():
        if target == candidate or target.startswith(candidate + "/"):
            return "entry"
    return None


def is_declared_deep(side: str, path: str) -> bool:
    """True when the contract places the category-relative *path* (:func:`classify_deep`)."""
    return classify_deep(side, path) is not None


def deep_entry_disagreements(side: str) -> tuple[str, ...]:
    """Where :data:`_DEEP_ENTRIES` contradicts the rest of the contract.

    The table is validated like the subcategory one, because a path string renders and a gate
    accepts it whether or not it means anything: a parent segment that is not a category of this
    side would invent a top-level directory, a ``*`` anywhere but a trailing segment is not a
    promise this module can match, and a file path that is also a row destination is two
    declarations of one name. Read by the contract generator; a table defect is fixed here.
    """
    _require_side(side)
    problems: list[str] = []
    seen: set[str] = set()
    for entry in _DEEP_ENTRIES[side]:
        parts = entry.path.split("/")
        if entry.path in seen:
            problems.append(f"{entry.path!r} is declared twice")
        seen.add(entry.path)
        if len(parts) < 2 or any(not part for part in parts):
            problems.append(f"{entry.path!r} is not a <category>/<name> path")
            continue
        if not layout.is_category(side, parts[0]):
            problems.append(f"{entry.path!r} names {parts[0]!r}, which is not a {side} category")
        if entry.kind not in (DEEP_FILE, DEEP_SUBTREE):
            problems.append(f"{entry.path!r} has unknown kind {entry.kind!r}")
        if "*" in entry.path and (entry.kind != DEEP_SUBTREE or not entry.path.endswith("/*")
                                  or "*" in entry.path[:-2]):
            problems.append(f"{entry.path!r}: only a subtree may use '*', and only as its last segment")
        if entry.kind == DEEP_FILE:
            for name, target in layout.root_entries(side).items():
                if target == entry.path:
                    problems.append(f"{entry.path!r} is also the destination of root entry {name!r}")
    return tuple(problems)
