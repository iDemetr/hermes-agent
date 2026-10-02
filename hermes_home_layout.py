"""Authoritative table of what lives where under a Hermes home.

Import-safe, stdlib-only, no filesystem access at import: later tasks derive the
directory skeletons, the published contract doc and a validator from these tables,
so this module has to be DATA, not prose.

Two things forced it into existence:

* The docs and the code drifted apart. The published home layout promised nine
  root entries; the code wrote roughly 120. Nobody could tell which list was
  true, because the list was prose in one place and scattered string literals in
  the other.
* Nothing stopped the directory skeleton from CREATING legacy names.
  ``hermes_cli.config._HERMES_HOME_SUBDIRS`` still scaffolds ``image_cache``,
  ``audio_cache`` and ``pairing`` at a fresh home — directories the code
  immediately reads through ``get_hermes_dir()``'s legacy fallback, so a new
  install materialises the old layout before it has a single byte of data.

Two sides, because there are two roots and they hold different things:

* the **profile side** is one profile home — ``hermes_constants.get_hermes_home()``
* the **data side** is the data root holding every profile —
  ``hermes_constants.get_default_hermes_root()``

Consumers: ``get_hermes_dir()``, the directory skeletons, the contract generator
and the validator, which reports a home's DERIVED names (relocatable and
adjacent) and its UNMANAGED names next to its real violations. Import it; do
not import ``hermes_constants`` from here (that would invert the dependency the
table exists to make checkable).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

PROFILE = "profile"
DATA = "data"

_SIDES = (PROFILE, DATA)


@dataclass(frozen=True)
class Category:
    """One top-level directory of a Hermes home, and what may be deleted from it."""

    name: str
    purpose: str
    disposable: bool


PROFILE_CATEGORIES: tuple[Category, ...] = (
    Category("cache", "Regenerable data: model catalogs, screenshots, tool spill, scratch. Safe to delete; nothing is lost.", True),
    Category("state", "Runtime state safe to lose between runs: gateway status, queues, heartbeats, db locks.", True),
    Category("runtime", "Ephemeral process state: active sessions, sandboxes, spawn trees, install locks.", True),
    Category("logs", "Append-only diagnostics: agent.log, errors.log, gateway.log, curator/.", True),
    Category("backups", "Operator-recoverable copies: config backups, pre-update db snapshots.", False),
    Category("platforms", "Per-platform adapter state: pairing stores, sessions, tokens, sidecars.", False),
    Category("sessions", "Gateway session records and exports.", False),
    Category("memories", "Long-lived agent memory: MEMORY.md, USER.md.", False),
    Category("skills", "Agent-created and user skills.", False),
    Category("plugins", "Installed plugins and their install metadata.", False),
    Category("cron", "Scheduled jobs, job locks, execution ledger.", False),
    Category("hooks", "User hooks.", False),
    Category("checkpoints", "Turn checkpoints and rollback state.", False),
    Category("state-snapshots", "Pre-update quick snapshots, one directory per profile.", False),
    Category("lsp", "Language servers and their node_modules.", False),
    Category("desktop", "Desktop app per-profile state.", False),
    Category("gateway-service", "Generated service wrappers (gateway.cmd/.vbs).", False),
    Category("skins", "User skins.", False),
    Category("pets", "Pet mascots: one directory per slug holding pet.json and its spritesheet, plus cached thumbnails.", False),
    Category("pastes", "Debug pastes and pending pastes.", True),
    Category("pending", "Pending submitters awaiting approval or install.", True),
    Category("scripts", "User scripts referenced by cron and webhooks.", False),
    Category("pending-messages", "Outbound messages buffered during shutdown.", True),
)

DATA_ROOT_CATEGORIES: tuple[Category, ...] = (
    Category("profiles", "Every profile home, including the default.", False),
    Category("kanban", "Kanban boards, workspaces and the kanban database.", False),
    Category("platforms", "Cross-profile platform state and relay queues.", False),
    Category("shared", "Shared credential stores the user manages. Never moved.", False),
    Category("cache", "Regenerable cross-profile data. Safe to delete.", True),
    Category("state", "Cross-profile runtime state and the shared state database.", True),
    Category("runtimes", "Downloaded local runtimes (llama.cpp and friends).", True),
    Category("models", "Downloaded model weights.", True),
)

_CATEGORIES: dict[str, tuple[Category, ...]] = {
    PROFILE: PROFILE_CATEGORIES,
    DATA: DATA_ROOT_CATEGORIES,
}

# Home-root entry -> category-relative home, grounded in a real inventory of a
# populated home rather than in what the docs claimed. Forward slashes, first
# segment is the owning category.
PROFILE_ROOT_ENTRIES: dict[str, str] = {
    ".migrated-from-root.json": "state/.migrated-from-root.json",
    "local-patches.stamp": "state/local-patches.stamp",
    ".skills_prompt_snapshot.json": "cache/prompt-snapshot.json",
    "models_dev_cache.json": "cache/models/models_dev.json",
    "models_dev_cache.etag": "cache/models/models_dev.etag",
    "provider_models_cache.json": "cache/models/provider.json",
    "ollama_cloud_models_cache.json": "cache/models/ollama_cloud.json",
    "context_length_cache.yaml": "cache/models/context_length.yaml",
    "sticker_cache.json": "state/sticker_cache.json",
    "processes.json": "state/processes.json",
    "channel_directory.json": "state/channel_directory.json",
    "channel_aliases.json": "state/channel_aliases.json",
    "gateway_state.json": "state/gateway_state.json",
    "gateway_voice_mode.json": "state/gateway_voice_mode.json",
    "gateway.pid": "runtime/gateway.pid",
    "gateway.lock": "runtime/gateway.lock",
    # NOT here: ``auth.lock``. It is ``auth_path.with_suffix(".lock")`` from
    # ``hermes_cli.auth._auth_store_lock`` -- a name DERIVED from ``auth.json``, which
    # identity detection pins to the home root. It is declared ADJACENT in
    # ``_DERIVED_ENTRIES[PROFILE]`` instead, for the same reason ``state.db``'s sidecars
    # are: the base never moves, so nothing that belongs to it may either.
    ".backup.lock": "runtime/backup.lock",
    ".mcp-discovery.lock": "runtime/mcp-discovery.lock",
    ".sync.lock": "runtime/sync.lock",
    "gateway-starts.log": "logs/gateway-starts.log",
    "interrupt_debug.log": "logs/interrupt_debug.log",
    "pending_messages": "pending-messages",
    "plugin-update-checks": "cache/plugin-update-checks",
    "source-checks": "cache/source-checks",
    "sandboxes": "runtime/sandboxes",
    "terminal-sessions": "runtime/terminal-sessions",
    "spawn-trees": "runtime/spawn-trees",
    "bot-desktop": "runtime/bot-desktop",
    "bot_relay": "platforms/relay",
    "projects.db": "state/projects.db",
    "verification_evidence.db": "state/verification_evidence.db",
    "response_store.db": "state/response_store.db",
    "memory_store.db": "state/memory_store.db",
    "a2a_audit.jsonl": "platforms/a2a/audit.jsonl",
    "slack_tokens.json": "platforms/slack/tokens.json",
    "google_token.json": "platforms/google_chat/token.json",
    "google_chat_thread_counts.json": "platforms/google_chat/thread_counts.json",
    "google_chat_bot_id.json": "platforms/google_chat/bot_id.json",
    "google_chat_user_tokens": "platforms/google_chat/user_tokens",
    "google_chat_user_oauth_pending": "platforms/google_chat/user_oauth_pending",
    "feishu_comment_rules.json": "platforms/feishu/comment_rules.json",
    "feishu_comment_pairing.json": "platforms/feishu/comment_pairing.json",
    "feishu_seen_message_ids.json": "platforms/feishu/seen_message_ids.json",
    "honcho.json": "state/memory/honcho.json",
    "mem0.json": "state/memory/mem0.json",
    # NOT here: ``.hermes-update-in-progress`` (and its ``.mutex`` sidecar). It is pinned
    # in ``PROFILE_IDENTITY_FILES`` below, because FOUR non-Python owners read it at the home
    # root and this table has no authority over where they look.
    ".update_check": "state/update_check",
    ".hermes_history": "state/history",
    "moa-traces": "cache/moa-traces",
    "telemetry": "state/telemetry",
    # The ``name -> name`` rows below are the categories themselves (identity
    # mapping). They carry no placement decision, but listing them means the
    # validator sees every declared category as a declared root entry and cannot
    # report one as undeclared.
    "checkpoints": "checkpoints",
    "memories": "memories",
    "skills": "skills",
    "plugins": "plugins",
    "cron": "cron",
    "hooks": "hooks",
    "logs": "logs",
    "sessions": "sessions",
    "backups": "backups",
    "state-snapshots": "state-snapshots",
    "lsp": "lsp",
    "desktop": "desktop",
    "gateway-service": "gateway-service",
    "skins": "skins",
    "pets": "pets",
    "pastes": "pastes",
    "pending": "pending",
    "scripts": "scripts",
    "platforms": "platforms",
    "cache": "cache",
    "state": "state",
    "runtime": "runtime",
}

DATA_ROOT_ENTRIES: dict[str, str] = {
    "kanban.db": "kanban/kanban.db",
    "shared-state.db": "state/shared-state.db",
    "spawn-ledger.json": "state/spawn-ledger.json",
    "bot_relay": "platforms/relay",
    "install_id": "state/install_id",
    # Build receipts. A receipt records what a build produced, and the next build
    # produces another one, so losing one costs a rebuild and nothing else --
    # ``gui_uninstall.source_built_gui_artifacts`` already lists the desktop one
    # as a removable source-build artifact beside ``dist/``/``release/``/
    # ``node_modules``. Current builders publish ``hermes-build.json`` inside the
    # product's out directory (``scripts/build/freshness.mjs``); these are the
    # home-root spelling of the same receipt.
    "desktop-build-stamp.json": "cache/desktop-build-stamp.json",
    "web-ui-build-stamp.json": "cache/web-ui-build-stamp.json",
    # The TUI's flash-free theme boot cache (``ui-tui/src/lib/themeBoot.ts``,
    # resolved against ``HERMES_HOME``). Its own docstring calls it "a hint, never
    # an authority" and calls a failed write cosmetic: the next launch just flashes
    # once and repopulates it from the gateway skin and the terminal's own answers.
    "tui-theme-boot.json": "cache/tui-theme-boot.json",
    # Locks, not data. ``.backup.lock`` is the cross-process backup slot
    # (``hermes_cli.backup._backup_operation_lock``) and ``auth.lock`` is
    # ``auth_path.with_suffix(".lock")`` from ``hermes_cli.auth._auth_store_lock``
    # guarding one ``auth.json`` transaction. Both writers CREATE the file themselves, so
    # there is nothing in it worth preserving, and both are advisory locks whose byte is
    # meaningless once the holder is gone -- which is the whole argument for moving either.
    #
    # They are NOT the same case, and that difference is the reason only one of them is a
    # root entry. ``.backup.lock`` is a LITERAL: every caller spells it, and it guards a
    # whole-home operation rather than one file, so ``state/`` is where it belongs.
    # ``auth.lock`` is DERIVED from a file that is PINNED at the root, by a single
    # ``with_suffix`` that also serves the global-root store and every write-through target.
    # Special-casing "the profile one" would give one lock NAME three spellings depending on
    # which store is being guarded -- the split ``DATA_ROOT_IDENTITY_FILES`` already refuses
    # at ``active_profile``. So ``auth.lock`` is ADJACENT on BOTH sides
    # (``_DERIVED_ENTRIES``, category None) and never relocated; the data-side row that
    # placed it under ``state/`` had no reader ever repointed, which is how a contract row
    # and the file on disk drift apart in the first place.
    ".backup.lock": "state/.backup.lock",
    # NOT here: ``auth.lock`` -- see the ADJACENT row in ``_DERIVED_ENTRIES[DATA]``.

    # NOT here: ``kanban.db.init.lock`` and ``kanban.db.dispatch.lock``. They are not
    # root ENTRIES but filesystem-derived names, so they are declared in
    # ``_DERIVED_ENTRIES[DATA]`` (ADJACENT) rather than with a destination here: the
    # data-root migration moves ``kanban.db`` and its locks into ``kanban/``
    # together, at which point neither is a home-root name at all. What they must
    # never do is move apart -- see that row.
    "profiles": "profiles",
    "kanban": "kanban",
    "shared": "shared",
    "platforms": "platforms",
    "cache": "cache",
    "state": "state",
    "runtimes": "runtimes",
    "models": "models",
}

_ROOT_ENTRIES: dict[str, dict[str, str]] = {
    PROFILE: PROFILE_ROOT_ENTRIES,
    DATA: DATA_ROOT_ENTRIES,
}

# Files that MUST stay at the home root and must never be moved: they are what
# ``hermes_constants._HERMES_HOME_MARKERS`` / ``_PROFILE_IDENTITY_MARKERS`` read
# to answer "is this a Hermes home" and "is this a live profile". Moving one
# silently makes the home look like an arbitrary directory, and the profile stops
# being listed, served and resolvable with ``-p``.
#
# A name is also pinned here when it is read at the root by an owner that is NOT
# Python -- the same reason ``active_profile`` is on the data side. Relocating such a
# name on this side's say-so splits one protocol across two spellings, and every
# owner that was not repointed keeps reading the old path in silence.
PROFILE_IDENTITY_FILES: tuple[str, ...] = (
    "config.yaml", ".env", "SOUL.md", "auth.json", "state.db",
    "profile.yaml", "HERMES.md", "IDENTITY.md",
    # ``.hermes-update-in-progress`` is the update concurrency guard, and it is a
    # CROSS-LANGUAGE constant: these four owners read it at the home root and none of them
    # reads this table --
    #   * the Electron desktop: ``apps/desktop/electron/update-marker.ts``,
    #     ``remote-lifecycle.ts`` (which also uses the ``.mutex`` sidecar), and
    #     ``managed-ssh-update.ts``;
    #   * the Tauri updater: ``apps/bootstrap-installer/src-tauri/src/paths.rs``
    #     (``update_in_progress_marker``) plus twelve sites in ``update.rs``;
    #   * ``scripts/desktop-update/posix.sh``;
    #   * ``scripts/desktop-update/windows.ps1``.
    # ``hermes_cli.update_lock.update_marker_path`` resolves against the PROCESS home for
    # exactly this reason and ``hermes_cli/update_lock.py`` documents the marker as a
    # designed cross-language contract. Placing it under ``state/`` from Python alone put
    # the guard in two files, and two updaters -- one Python, one not -- would each have
    # held "the" lock at the same time, which is the one thing this marker exists to stop.
    # So: do not re-propose the move. Adding a relocation row here cannot fix it; there
    # is no relocation that four unconsulted owners would follow.
    #
    # ``.hermes-update-in-progress.mutex`` is the desktop's sidecar mutex (same
    # ``remote-lifecycle.ts`` sites). It was declared nowhere at all, so a home carrying one
    # -- every home a desktop update has ever touched -- was reported as an ``undeclared``
    # regression by the validator. It travels with the marker it guards and is pinned for
    # the same reason.
    ".hermes-update-in-progress", ".hermes-update-in-progress.mutex",
)

DATA_ROOT_IDENTITY_FILES: tuple[str, ...] = (
    # ``MIGRATED_TO_PROFILES_DEFAULT.md`` is the root migration pointer read by
    # ``hermes_constants._root_is_migrated``. ``active_profile`` is the sticky
    # profile pointer, read at the ROOT by ``_warn_profile_fallback_once`` and
    # ``hermes_cli.profiles._get_active_profile_marker`` — which is why it must
    # NOT also appear in ``DATA_ROOT_ENTRIES`` pointing under ``state/``: the
    # two spellings cannot both be true, and the root one is the one on disk.
    "MIGRATED_TO_PROFILES_DEFAULT.md", "active_profile",
    # ``auth.json`` is the machine-wide credential store
    # (``hermes_cli.auth._global_auth_file_path`` returns ``<data root>/auth.json`` under profile
    # mode), and the ``shared`` category above already says the credential stores the user manages
    # never move. It was undeclared until now, which meant a profile-mode install reported its own
    # global auth store as an ``undeclared`` regression — and, worse, left the ADJACENT
    # ``auth.lock`` row below with a base no table claimed.
    "auth.json",
)

_IDENTITY_FILES: dict[str, tuple[str, ...]] = {
    PROFILE: PROFILE_IDENTITY_FILES,
    DATA: DATA_ROOT_IDENTITY_FILES,
}


@dataclass(frozen=True)
class DerivedEntry:
    """A name the filesystem derives from a declared entry, matched as
    ``base + prefix + "*" + suffix`` with a single ``*`` standing for the part
    that varies (a timestamp, a pid, a maintenance kind).

    ``category is None`` means ADJACENT: the name must stay beside ``base`` and
    is never relocated. SQLite sidecars are the reason this exists -- moving a
    ``-wal``/``-shm`` away from its database corrupts it, so a rule that said
    "these belong in state/" would be actively harmful.

    ``replaces_suffix`` covers the other way a name derives: ``Path.with_suffix``
    swaps a file's extension rather than extending it, so ``auth.json`` yields
    ``auth.lock`` — a name no ``base + prefix + * + suffix`` pair can express,
    because there is no common head. The match is then the base's STEM plus
    ``suffix``, and ``base`` is still reported whole so a reader can be told what
    the name belongs beside. Without it, a locked store's guard has nowhere to be
    declared and a healthy home reports it as undeclared.
    """

    base: str
    prefix: str
    suffix: str
    category: str | None
    replaces_suffix: bool = False


# The declared root entries are literal names, but a real home also holds the
# names the FILESYSTEM derives from them: SQLite writes ``state.db-wal`` beside
# its database, a maintenance run writes ``state.db.<kind>.lock``, the updater
# writes a ``.bak`` snapshot beside the file it copied. A table of literal
# entries cannot list any of those, so the validator reported every one of them
# as a violation on a real, healthy home.
#
# Order is part of the contract: the table is scanned in order and the first
# match wins, so the ADJACENT sidecar rows come before the ``.lock``/``.bak``
# rows for the same base.
_DERIVED_ENTRIES: dict[str, tuple[DerivedEntry, ...]] = {
    PROFILE: (
        # ADJACENT. SQLite resolves ``-wal``/``-shm``/``-journal`` against the
        # exact database path, so these must stay immediately beside
        # ``state.db`` — which identity detection pins to the home root. These
        # suffixes are spelled the way SQLite appends them to ``state.db``
        # (``state.db-wal``), not with the database's own extension repeated.
        DerivedEntry("state.db", "", "-wal", None),
        DerivedEntry("state.db", "", "-shm", None),
        DerivedEntry("state.db", "", "-journal", None),
        # ADJACENT, and the only non-SQLite row on this side. ``auth.lock`` is
        # ``auth_path.with_suffix(".lock")``, so the name is a function of its base rather than
        # an independent name, and its base is PINNED: ``auth.json`` is what identity detection
        # reads, exactly like ``state.db``. Every argument the ``state.db`` sidecars get above
        # applies to it -- one derivation site (``hermes_cli.auth._auth_store_lock``) serving
        # the profile store, the global-root store and every write-through target, so a
        # "relocate it, but only for the profile" rule would give one lock NAME three
        # spellings. A lock's content is meaningless once its holder is gone, so the only
        # thing its location buys is adjacency, and adjacency is what this row declares.
        #
        # ``replaces_suffix`` because ``with_suffix`` swaps the extension: the match is the base's
        # stem ("auth") plus the new one, so a hypothetical ``author.lock`` matches too. That
        # looseness only ever declares an extra name ADJACENT, and ADJACENT is the safe
        # direction -- it means "stays where it is", never "gets moved somewhere new".
        DerivedEntry("auth.json", "", ".lock", None, replaces_suffix=True),
        # RELOCATABLE. Same base, a varying segment in the middle. These are the admission
        # locks ``hermes_state_common.fts_rebuild_admission`` and
        # ``hermes_state_repair._open_lock_file`` create themselves (``a+b``) and guard work
        # rather than data, so unlike the sidecars above they do not have to resolve against
        # the database path and may live under ``state/``.
        DerivedEntry("state.db", "", ".lock", "state"),
        DerivedEntry("state.db", "", ".bak", "backups"),
        # RELOCATABLE, and the one derived row whose adjacency question has an answer worth
        # writing down. ``config.yaml`` is PINNED, so the obvious reason to keep its backups
        # beside it is that they are pinned too — and that reason does not hold. The writer
        # (``hermes_cli.post_update._backup_existing``) COPIES the file (``shutil.copy2``), so
        # the config it protects is never half-written and the pair never has to share a
        # directory; the rollback (``_restore_backups``) walks the ``{original: backup}``
        # mapping the writer returned rather than re-deriving a name from the home, so a
        # restore finds exactly what the writer wrote wherever that is; and the write the copy
        # precedes is ``atomic_config_write``, which stages and replaces inside
        # ``config.yaml``'s own directory, so its atomicity is a property of THAT directory.
        # ``hermes_cli.config_backups`` had already made the same move for its own copies and
        # recorded why: ``backups/`` is excluded from full backups, so copies there never nest.
        # A name this row does not match keeps the beside-the-original spelling it always had.
        DerivedEntry("config.yaml", ".bak-", "", "backups"),
    ),
    # The data side declares no ADJACENT rows for SQLite itself: its two databases
    # are RELOCATABLE root entries (``kanban.db`` -> ``kanban/kanban.db``,
    # ``shared-state.db`` -> ``state/shared-state.db``), so a ``-wal``/``-shm``
    # follows the database it belongs to and is accounted for by that same move
    # rather than by a row of its own.
    #
    # It DOES declare the path-derived locks, and as ADJACENT. Both are siblings
    # of the database path, computed from it at the call site:
    # ``kanban_db_connect._cross_process_init_lock`` and ``._dispatch_tick_lock``
    # each build ``db_path.with_name(db_path.name + ".init.lock" / ".dispatch.lock")``,
    # and ``kanban_db_path`` is per board -- an ``HERMES_KANBAN_DB`` override wins,
    # the ``default`` board lands at ``<kanban_home()>/kanban.db`` and any other at
    # ``board_dir(slug)/kanban.db`` -- so one data root can hold several databases
    # and each lock is named after whichever one is in play. That derivation is what
    # makes adjacency load-bearing rather than tidy: a migration that moved
    # ``kanban.db`` into ``kanban/`` without its locks would leave the init and
    # dispatch guards flocking files beside a database nobody opens, and because
    # both locks are advisory their holders would each conclude they had exclusive
    # access. The guard would protect nothing while reporting that it holds.
    DATA: (
        # One row for both kinds, and deliberately not two: the middle segment is the
        # lock's own discriminator, so a third ``.<kind>.lock`` needs no row, and
        # nothing else at the data root both starts with ``kanban.db`` and ends with
        # ``.lock``.
        DerivedEntry("kanban.db", "", ".lock", None),
        # ADJACENT, and the same shape as the profile side's ``auth.json`` row above:
        # ``hermes_cli.auth._global_auth_file_path`` is the data root's own ``auth.json``,
        # so ``_auth_store_lock``'s one ``with_suffix(".lock")`` writes this lock HERE.
        # It was declared RELOCATABLE into ``state/`` with no reader ever repointed, which
        # is how a contract row and the file on disk drift apart in the first place.
        DerivedEntry("auth.json", "", ".lock", None, replaces_suffix=True),
    ),
}

# Names that can legitimately sit at a home root without being Hermes's to
# classify. The data root is very often the operator's OWN version-control
# repository, and a validator that calls ``.git`` a violation cries wolf on
# every real machine. ``.machine-root-migrated.json`` is this series' own
# convergence marker: Hermes writes it, but the operator owns the neighbourhood.
UNMANAGED_ENTRIES: dict[str, tuple[str, ...]] = {
    PROFILE: (".git", ".gitignore", ".gitattributes"),
    DATA: (".git", ".gitignore", ".gitattributes", ".machine-root-migrated.json"),
}

# The ``get_hermes_dir(new_subpath, old_name)`` pairs the codebase already knows,
# as a contract copy. It exists so the validator can prove no call site invents a
# pair that is not declared here, and so a future rename is a one-line change
# instead of a grep.
LEGACY_ALIASES: tuple[tuple[str, str], ...] = (
    ("image_cache", "cache/images"),
    ("audio_cache", "cache/audio"),
    ("video_cache", "cache/videos"),
    ("document_cache", "cache/documents"),
    ("browser_screenshots", "cache/screenshots"),
    ("web_cache", "cache/web"),
    ("temp_vision_images", "cache/vision"),
    ("temp_video_files", "cache/video"),
    ("piper_voices_cache", "cache/piper-voices"),
    ("delegation_cache", "cache/delegation"),
    ("exec_spill", "cache/exec"),
    ("computer_use_cache", "cache/computer_use"),
    ("pairing", "platforms/pairing"),
    ("whatsapp/session", "platforms/whatsapp/session"),
    ("whatsapp_cloud/media", "platforms/whatsapp_cloud/media"),
    ("matrix/store", "platforms/matrix/store"),
)

# Top-level directories a fresh home is created with, in creation order. The
# categories a home can hold are not the directories it scaffolds up front: an
# install that materialises a path nothing writes only teaches users to look in
# an empty place. Every declared category lands in exactly one of the two tables
# -- this one or _LAZY_CATEGORIES -- so none can fall through and be created by
# nothing.
#
# Category HEADS only. ``logs/curator`` is a subdirectory of the declared ``logs``
# category rather than a category of its own, so it is not this table's to carry;
# the consumer that knows WHY the curator needs its log dir before its first run
# (``hermes_cli.config``) is the one place that names it.
_SKELETON_DIRS: dict[str, tuple[str, ...]] = {
    PROFILE: (
        "sessions", "logs", "memories", "skills", "plugins", "cron", "hooks",
        # ``skins`` is scaffolded because it joins the run of categories holding
        # content the USER authors -- hooks, plugins, memories, skills, and now
        # skins -- which are the ones a user must be able to find and drop a file
        # into without reverse-engineering the layout first. ``backups`` is just
        # as user-facing and is still NOT scaffolded, and the difference is who
        # creates the file: a hand-written skin needs its directory to already
        # exist, while ``backups`` is a destination Hermes COPIES to, so the first
        # backup is the first moment that directory has any content.
        "skins",
        # ``pets`` is scaffolded on the same grounds as ``skins``, and for the
        # same reason it is not merely a destination Hermes copies into:
        # ``agent.pet.store.installed_pets`` admits any directory under ``pets/``
        # that holds a usable spritesheet, with no manifest entry and no Hermes
        # write, so a mascot a user authored by hand works exactly like an
        # installed one. It is the same shape of content (a curated display
        # asset) and the same reader contract, so it is scaffolded beside skins
        # rather than left to ``pets_dir()``'s lazy ``mkdir``.
        "pets",
    ),
    # Six of the data side's eight categories; ``runtimes`` and ``models`` are the
    # other two and are lazy below.
    DATA: ("profiles", "kanban", "shared", "state", "cache", "platforms"),
}

# The other half of the partition: categories created on first write, never
# scaffolded up front. Declared as a table (not derived) so the validator and the
# contract test can check it against the category table without re-deriving the
# rule, and so the reason each one is LAZY is recorded next to the decision rather
# than in a comment that can drift from it. Each reason is its first writer.
_LAZY_CATEGORIES: dict[str, dict[str, str]] = {
    PROFILE: {
        "state": "gateway status, queues, heartbeats -- the first run writes them",
        "runtime": "pid/lock/sandbox files appear on the first spawn, never before",
        "cache": "model catalogs and tool spill: written on first use, safe to wipe",
        "pending-messages": "outbound messages buffered by a shutdown that has not happened",
        "pastes": "a debug paste exists only once something has pasted",
        "pending": "submitters queue on first request, awaiting approval",
        "checkpoints": "written per turn, so a home with none has had no turn",
        "backups": "the first backup or pre-update snapshot writes it",
        "desktop": "the desktop app creates its own on launch, not the CLI",
        "gateway-service": "generated when a service is installed, not before",
        "lsp": "the first language-server install writes it",
        "platforms": "the first platform adapter writes its pairing/session state",
        "scripts": "user-authored alongside cron jobs; created by the user, not scaffolded",
        "state-snapshots": "the first pre-update snapshot writes it",
    },
    DATA: {
        "runtimes": "a runtime is downloaded by an install the user asked for",
        "models": "model weights are downloaded by an install the user asked for",
    },
}


def _require_side(side: str) -> None:
    if side not in _SIDES:
        raise ValueError(f"Unknown Hermes home side {side!r}; expected one of {', '.join(_SIDES)}.")


def category_names(side: str) -> tuple[str, ...]:
    """Top-level directory names declared for *side*, in declaration order."""
    return tuple(category.name for category in _CATEGORIES[side])


def root_entries(side: str) -> dict[str, str]:
    """Home-root entry -> category-relative home for *side*."""
    return dict(_ROOT_ENTRIES[side])


def identity_files(side: str) -> tuple[str, ...]:
    """Files pinned to the home root of *side* because identity detection reads them."""
    return _IDENTITY_FILES[side]


def classify(side: str, name: str) -> tuple[str, str] | None:
    """Return ``(category, path_within_home)`` for a home-root entry, or ``None``.

    Resolution order: identity file, then declared category, then declared root
    entry. Identity comes first because a pinned file must never be relocated by
    a placement row; a name declared in both tables would otherwise resolve by
    placement and quietly lose its pinned status.
    """
    _require_side(side)
    if name in _IDENTITY_FILES[side]:
        return "identity", name
    if is_category(side, name):
        return name, name
    mapped = _ROOT_ENTRIES[side].get(name)
    if mapped is None:
        return None
    return mapped.split("/", 1)[0], mapped


def is_category(side: str, name: str) -> bool:
    """True when *name* is a declared top-level directory of *side*."""
    _require_side(side)
    return name in {category.name for category in _CATEGORIES[side]}


def derived_entries(side: str) -> tuple[DerivedEntry, ...]:
    """Names derived from declared entries of *side*, in match order."""
    _require_side(side)
    return _DERIVED_ENTRIES[side]


def classify_derived(side: str, name: str) -> tuple[str | None, str] | None:
    """Return ``(category, base)`` for a name *name* derives from a declared entry.

    ``category is None`` means ADJACENT — the name belongs beside ``base`` and is
    never relocated. A ``None`` return means the name is not derived at all.

    Matching is a prefix/suffix comparison rather than a glob: the varying middle
    may be empty (a bare ``*``), and the two anchors may not overlap. A
    ``replaces_suffix`` row matches the base's stem plus ``suffix`` instead, because
    the name shares no head with the base at all.
    """
    _require_side(side)
    for entry in _DERIVED_ENTRIES[side]:
        anchor = entry.base.rsplit(".", 1)[0] if entry.replaces_suffix else entry.base
        head = anchor + entry.prefix
        if not name.startswith(head) or not name.endswith(entry.suffix):
            continue
        if len(name) < len(head) + len(entry.suffix):
            continue
        return entry.category, entry.base
    return None


def is_unmanaged(side: str, name: str) -> bool:
    """True when *name* is present in a home that Hermes neither creates nor classifies."""
    _require_side(side)
    return name in UNMANAGED_ENTRIES[side]


def unmanaged_entries(side: str, names: Iterable[str]) -> tuple[str, ...]:
    """Entries of *names* that are unmanaged, in input order, deduplicated.

    Same order/dedup contract as :func:`undeclared_entries`, kept separate so a
    report can distinguish "not ours to judge" from "a real violation".
    """
    _require_side(side)
    unmanaged: list[str] = []
    for name in names:
        if is_unmanaged(side, name) and name not in unmanaged:
            unmanaged.append(name)
    return tuple(unmanaged)


def undeclared_entries(side: str, names: Iterable[str]) -> tuple[str, ...]:
    """Entries of *names* that no table accounts for, in input order, deduplicated.

    Inventory order is preserved so a validator report reads like the directory
    listing the operator was looking at.

    Unmanaged names and derived names are accounted for, so they are skipped:
    a caller here wants real violations, not the operator's ``.git`` and not
    ``state.db-wal``.
    """
    _require_side(side)
    declared = set(_IDENTITY_FILES[side]) | {c.name for c in _CATEGORIES[side]} | set(_ROOT_ENTRIES[side])
    undeclared: list[str] = []
    for name in names:
        if name in declared or name in undeclared:
            continue
        if is_unmanaged(side, name) or classify_derived(side, name) is not None:
            continue
        undeclared.append(name)
    return tuple(undeclared)


def skeleton_dirs(side: str) -> tuple[str, ...]:
    """Top-level directories a fresh home is created with, in creation order."""
    _require_side(side)
    return _SKELETON_DIRS[side]


def lazy_categories(side: str) -> frozenset[str]:
    """Categories of *side* that are created on first write, never scaffolded up front."""
    _require_side(side)
    return frozenset(_LAZY_CATEGORIES[side])
