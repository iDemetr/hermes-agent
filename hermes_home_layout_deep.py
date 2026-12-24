"""The SECOND level of a Hermes home: the names below a category (TD-13).

A category answers "which directory"; this module answers "what lives inside it": the
subcategory groupings, the deep-entry table, and the pure readers the generator, the
validator and the resolver in ``hermes_constants`` ask.

Two mechanisms, and they are different promises:

* :class:`Subcategory` -- a GROUPING of home-root entries under one published name
  (``cache/models``); its members are rows that already exist in the placement table.
* :class:`DeepEntry` -- a name that never sat at the home root, placed directly
  (``cache/banner_snapshot.json`` a FILE, ``cron/output`` a SUBTREE, ``skills/*`` a CONTAINER).

Nothing here writes, and the facade ``hermes_home_layout`` stays the entry point for the
first level.
"""

from __future__ import annotations

from dataclasses import dataclass

import hermes_home_layout as layout
from hermes_home_layout import _require_side


@dataclass(frozen=True)
class Subcategory:
    """A named grouping of entries INSIDE one declared category.

    Not a second placement mechanism: ``entries`` holds home-root entry NAMES, never paths,
    and each of those names already carries its destination in
    :data:`PROFILE_ROOT_ENTRIES`. :func:`subcategory_disagreements` keeps the two tables
    answering about the SAME fact.

    ``name`` is the category-relative path (``cache/models``) and ``parent`` is the declared
    category it must sit inside, kept separately so a typo cannot invent a top-level
    directory.
    """

    name: str
    parent: str
    purpose: str
    entries: tuple[str, ...]

# Kinds of :class:`DeepEntry.profile`: a FILE is a name some reader must find, a SUBTREE is a
# directory whose members the owner generates and no reader can name in advance.
DEEP_FILE = "file"
DEEP_SUBTREE = "subtree"


@dataclass(frozen=True)
class DeepEntry:
    """A name the contract places BELOW a category, which is not a home-root entry.

    ``path`` is category-relative and keeps the full path, so a deep name needs no separate
    category argument and two categories cannot claim one basename by accident. ``kind``:
    :data:`DEEP_FILE` is exactly this path, one name a reader resolves; :data:`DEEP_SUBTREE`
    is this directory and everything below it, owned by one generator; a trailing ``/*``
    means the CHILD name is generated too (``skills/*``).

    Not a placement table: nothing here is migrated, because nothing here ever lived
    somewhere else.
    """

    path: str
    kind: str
    purpose: str

# The second-level names the contract places: a grouping, a file a reader must find by name,
# a tree one owner generates, or a container whose child name is the user's. An undeclared
# name is a ``KeyError`` at the call site, not a silent second spelling.
_DEEP_ENTRIES: dict[str, tuple[DeepEntry, ...]] = {
    layout.PROFILE: (
        # --- cache/ ---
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
        DeepEntry("cron/inflight_forced_releases.jsonl", DEEP_FILE,
                  "Forced-release records from the stale inflight guard (cron.scheduler)."),
        DeepEntry("cron/usage_audit.jsonl", DEEP_FILE,
                  "Per-fire usage audit records (cron.scheduler)."),
        DeepEntry("cron/external-workers", DEEP_SUBTREE,
                  "Handoff payloads and acknowledgements for external cron workers."),
        DeepEntry("gateway/dead_targets.json", DEEP_FILE,
                  "Confirmed-dead send targets (gateway.dead_targets)."),
        DeepEntry("gateway/restart_loop.json", DEEP_FILE,
                  "Boot timestamps used by the restart-loop guard."),
        DeepEntry("gateway/discord_message_recovery.db", DEEP_FILE,
                  "The profile-scoped Discord completed-message ledger."),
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
        DeepEntry("logs/gateway-shutdown-diag.log", DEEP_FILE,
                  "The detached gateway shutdown forensic probe output."),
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
        # Upstream 84a7817 deep entities placed by our contract.
        # ``state/telemetry/shared_metrics`` is covered by the ``telemetry`` root row
        # (whole subtree); second-level deep rows only, matching classify_deep's depth.
        DeepEntry("state/auth/google_oauth.json", DEEP_FILE,
                  "Per-profile Google OAuth credentials (gateway.platforms.base)."),
        DeepEntry("state/dashboard-themes", DEEP_SUBTREE,
                  "Dashboard theme YAMLs, one file per theme."),
        DeepEntry("state/dashboard_auth/basic-revoked-sessions.json", DEEP_FILE,
                  "Revoked dashboard basic-auth sessions (plugins.dashboard_auth.basic)."),
        DeepEntry("state/plugin-data", DEEP_SUBTREE,
                  "Per-plugin persistent storage, one directory per plugin."),
        DeepEntry("state/skill-bundles", DEEP_SUBTREE,
                  "Skill bundle YAML definitions."),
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
        DeepEntry("kanban/.dispatcher.lock", DEEP_FILE,
                  "The kanban dispatcher lock (gateway.kanban_watchers)."),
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

# The second-level groupings. ``cache/models`` holds the FETCHED PROVIDER CATALOGS and the
# capability metadata derived from them. The model-shaped MEASUREMENTS that sit loose in
# ``cache/`` (``local_endpoint_probes.json``, ``image_token_costs.json``) are not catalogs.
_SUBCATEGORIES: dict[str, tuple[Subcategory, ...]] = {
    layout.PROFILE: (
        Subcategory(
            "cache/models",
            "cache",
            "Fetched provider model catalogs and the capability metadata derived from them: "
            "which models a provider offers, their context lengths, and what they can do.",
            (
                "models_dev_cache.json", "models_dev_cache.etag",
                "provider_models_cache.json", "ollama_cloud_models_cache.json",
                "context_length_cache.yaml",
                "openrouter_model_metadata.json", "endpoint_model_metadata.json",
                "reasoning_caps.json", "nous_recommended_cache.json",
                "model_catalog.json", "openrouter_curated_catalog.json",
                "router_catalog.json",
            ),
        ),
        # Declared so an operator listing ``backups/`` can tell the live shadow store from a
        # restorable pre-update archive, and so the contract page and validator see it.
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
    # No second-level grouping below the data root today; the key is here so the first one is
    # declared rather than discovered.
    layout.DATA: (),
    # No second-level grouping below the install root today either, and its ``cache/`` and
    # ``tools/`` mean something different from the other two roots' names.
    layout.INSTALL: (),
}

def subcategories(side: str) -> tuple[Subcategory, ...]:
    """The declared second-level groupings of *side*, in declaration order."""
    _require_side(side)
    return _SUBCATEGORIES[side]


def classify_subcategory(side: str, name: str) -> Subcategory | None:
    """The subcategory that OWNS home-root entry *name*, or ``None``.

    Keyed on the home-root NAME, not on the destination: ``models_dev_cache.json`` is owned
    by ``cache/models`` even though its row places it at a renamed ``models_dev.json``.
    """
    _require_side(side)
    for subcategory in _SUBCATEGORIES[side]:
        if name in subcategory.entries:
            return subcategory
    return None


def subcategory_disagreements(side: str) -> tuple[str, ...]:
    """Where :data:`_SUBCATEGORIES` and :data:`_ROOT_ENTRIES` disagree about one entry.

    Both directions, because it is one defect: a grouping that exists in one table and not
    the other renders and validates anyway. Read by the contract generator, which refuses to
    render a page over a grouping that does not hold.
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

    ``candidate`` is always ``<category>/<second segment>``, so a ``.../*`` pattern matches
    when the child name is the generated one.
    """
    if pattern.endswith("/*"):
        return candidate.split("/", 1)[0] == pattern[:-2]
    return candidate == pattern or candidate.startswith(pattern + "/")


def classify_deep(side: str, path: str) -> str | None:
    """Which table declares the category-relative *path* at level 2, or ``None``.

    *path* is ``<category>/<segment>[/...]``. Returns the declaring mechanism
    (``category``, ``subcategory``, ``deep-file``, ``deep-subtree``, ``entry``) or ``None``.
    Only the first two segments are judged: each entry kind owns everything below its own.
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

    A path string renders and a gate accepts it whether or not it means anything: a parent
    segment that is not a category would invent a top-level directory, a ``*`` anywhere but a
    trailing segment is not a promise this module can match, and a file path that is also a
    row destination is two declarations of one name.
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
