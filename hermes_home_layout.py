"""Authoritative table of what lives where under a Hermes home.

Import-safe, stdlib-only, no filesystem access at import: the directory skeletons,
the published contract doc and a validator are all derived from these tables, so
this module holds DATA, not logic.

Three sides, because there are three roots and they hold different things:

* the **profile side** is one profile home — ``hermes_constants.get_hermes_home()``
* the **data side** is the data root holding every profile —
  ``hermes_constants.get_default_hermes_root()``
* the **install side** is the install root holding the checkout this process runs
  from and its machine-wide payload — ``hermes_constants.get_install_root_dir()``

Ask :func:`sides` for the list; do not write down two of them.

Import this module; do not import ``hermes_constants`` from here (that would
invert the dependency the table exists to make checkable).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

PROFILE = "profile"
DATA = "data"
INSTALL = "install"

_SIDES = (PROFILE, DATA, INSTALL)


@dataclass(frozen=True)
class Category:
    """One top-level directory of a Hermes home, and what may be deleted from it."""

    name: str
    purpose: str
    disposable: bool


PROFILE_CATEGORIES: tuple[Category, ...] = (
    Category("cache", "Regenerable data: model catalogs, screenshots, tool spill, scratch. Safe to delete; nothing is lost.", True),
    # NOT disposable: `state` is MIXED -- pid/lock/queue rows rebuild, but the four
    # .db stores are this profile's only copy and nothing mirrors them.
    Category(
        "state",
        "Runtime state (disposable) AND durable SQLite stores (not): the pid/lock/queue rows "
        "rebuild on the next run, while projects.db, verification_evidence.db, "
        "memory_store.db and response_store.db are this profile's only copies.",
        False,
    ),
    Category("runtime", "Ephemeral process state: active sessions, sandboxes, spawn trees, the spawn ledger, install locks.", True),
    Category("logs", "Append-only diagnostics: agent.log, errors.log, gateway.log, curator/.", True),
    Category("backups", "Operator-recoverable copies, kept so a previous state can be restored: pre-update full archives, pre-update quick snapshots, config backups, the pre-update db .bak files, and the /rollback shadow store at checkpoints/ (git objects deduplicated across every working directory this profile has snapshotted).", False),
    Category("platforms", "Per-platform adapter state: pairing stores, sessions, tokens, sidecars.", False),
    Category("sessions", "Gateway session records and exports.", False),
    Category("memories", "Long-lived agent memory: MEMORY.md, USER.md.", False),
    Category("skills", "Agent-created and user skills.", False),
    Category("plugins", "Installed plugins and their install metadata.", False),
    Category("cron", "Scheduled jobs, job locks, execution ledger.", False),
    # NOT disposable: dead targets, restart-loop history and the Discord recovery ledger are
    # the profile's only copies of gate decisions and completed-message records.
    Category("gateway", "Per-profile gateway guard and recovery stores.", False),
    Category("hooks", "User hooks.", False),
    # Disposable: `try_install` runs `npm install --prefix <home>/lsp`. With
    # `lsp.install_strategy` manual/off only a probe runs, so a wipe is permanent.
    Category("lsp", "Regenerable npm staging tree for language servers: node_modules plus the linked binaries in bin/.", True),
    Category("desktop", "Desktop app per-profile state.", False),
    Category("gateway-service", "Generated service wrappers (gateway.cmd/.vbs).", False),
    Category("skins", "User skins.", False),
    Category("pets", "Pet mascots: one directory per slug holding pet.json and its spritesheet, plus cached thumbnails.", False),
    # NOT disposable: the avatar is the only copy of a user-uploaded image.
    Category(
        "assets",
        "Profile display assets managed through the desktop/TUI: avatar images as "
        "assets/avatar.<png|jpg|webp>, written atomically by the profiles.set_asset RPC.",
        False,
    ),
    Category("pastes", "Debug pastes and pending pastes.", True),
    # Declared in place: `@file:` resolution and the sandbox mount read the
    # `<home>/composer-pastes` literal, and persisted refs spell it.
    Category(
        "composer-pastes",
        "Desktop's staged large text pastes: composer-pastes/pasted_content_*.txt, written by "
        "apps/desktop/electron/composer-paste.ts and attached as @file:.",
        True,
    ),
    # NOT disposable: staged, unapproved authored text that exists nowhere else --
    # nothing regenerates a rejected proposal.
    Category(
        "pending",
        "Staged authored content awaiting /memory pending or /skills pending review: "
        "pending/<memory|skills>/<id>.json, each a proposed write nothing has applied yet.",
        False,
    ),
    Category("scripts", "User scripts referenced by cron and webhooks.", False),
    Category("pending-messages", "Outbound messages buffered during shutdown.", True),
    # Declared in place: each owner resolves a bare `<home>/<name>` literal.
    # `workspace` holds user-authored trees, so it is never relocated.
    Category(
        "workspace",
        "The user project tree plugins keep state under, currently "
        "workspace/meetings/ for the google_meet plugin. User-authored; never relocated.",
        False,
    ),
    Category(
        "home",
        "Back-compat HOME for tool subprocesses (containers persist state here): "
        "hermes_constants.get_subprocess_home().",
        False,
    ),
    # NOT disposable: only copy of credentials, and the payload is unrecoverable
    # without its key.
    Category(
        "vault",
        "Encrypted, profile-scoped credential vault for browser autofill: vault.json.enc "
        "(Fernet-encrypted items), vault.key, and the .vault.lock guard.",
        False,
    ),
    Category(
        ".curator_backups",
        "Content-addressed skill-content blobs for tools/skill_ledger.py (blobs/). Distinct "
        "from the curator's tar snapshots under skills/.curator_backups/.",
        False,
    ),
)

DATA_ROOT_CATEGORIES: tuple[Category, ...] = (    Category("profiles", "Every profile home, including the default.", False),
    Category("kanban", "Kanban boards, workspaces and the kanban database.", False),
    Category("platforms", "Cross-profile platform state and relay queues.", False),
    # Deleting the contents is silent: `desktopPluginsRoot()`'s `ensureDir` recreates
    # only the empty root, and an empty list looks like "never installed".
    Category(
        "desktop-plugins",
        "App-level desktop plugin root: one directory per installed desktop plugin, each with its "
        "materialized desktop half and .hermes-package.json. App-wide by construction — never "
        "profile-scoped. Installed third-party code; not regenerable.",
        False,
    ),
    Category("shared", "Cross-profile state the user manages: the shared credential stores and the shared state database.", False),
    Category(
        "backups",
        "Operator-recoverable copies at the data root: full pre-update and pre-migration "
        "archives, and quick snapshots of cross-profile state. Each is the only copy; "
        "nothing regenerates them.",
        False,
    ),
    Category("cache", "Regenerable cross-profile data. Safe to delete.", True),
    Category("state", "Cross-profile runtime state: the backup slot, install id and the TUI's boot hint.", True),
    Category(
        "logs",
        "Install-wide diagnostics with no single profile owner: the update and pm receipts "
        "under logs/update_receipts/, read by the CLI (hermes pm status) and the desktop. "
        "The per-profile logs/update_receipts/ spelling is legacy; nothing writes it.",
        True,
    ),
    Category("runtimes", "Downloaded local runtimes (llama.cpp and friends).", True),
    Category("models", "Downloaded model weights.", True),
)

# Order: non-disposable first, then disposable, so the `disposable` column
# reads at a glance.
INSTALL_CATEGORIES: tuple[Category, ...] = (
    Category("hermes-agent", "The source checkout this install runs. Not regenerable: it IS the install.", False),
    # The one install-side category a human writes into: a reinstall that wipes the
    # install root takes these skills, and nothing else holds them.
    Category(".agents", "Hermes' own agent directory: user skills, plugins and agent state.", False),
    # Not disposable: between deleting the shims and reinstalling, `hermes` is off
    # PATH, so every fixing command is the missing one.
    Category("bin", "Installed launcher shims on PATH. Recreated by re-running the installer, not by deleting.", False),
    # Below this line everything is re-fetched or rebuilt, so the flag can be cheap.
    Category("tools", "Managed language runtimes (Python, Node) downloaded per install.", True),
    Category("installs", "Staged install payloads, one per resolved commit.", True),
    # `scratch/` is per-home, not here: a shared dir collides on fixed filenames and
    # one profile's pruner would reap another's live tool output.
    Category("cache", "Install-side cache: partial downloads, uv cache and build stamps. Per-home scratch lives under each profile's cache/, not here.", True),
    Category("logs", "Machine diagnostics that belong to no single profile: desktop.log.", True),
)


_CATEGORIES: dict[str, tuple[Category, ...]] = {
    PROFILE: PROFILE_CATEGORIES,
    DATA: DATA_ROOT_CATEGORIES,
    INSTALL: INSTALL_CATEGORIES,
}

# Home-root entry -> category-relative home (forward slashes; first segment is the
# owning category).
PROFILE_ROOT_ENTRIES: dict[str, str] = {
    # Fork-only: no literal or dynamic writer in upstream 84a7817; our fork's
    # update_cmd_fleet_localpatch.py:28,44 resolves the profile copy through
    # get_hermes_home_path(..., category="state").
    "local-patches.stamp": "state/local-patches.stamp",
    ".skills_prompt_snapshot.json": "cache/prompt-snapshot.json",
    "models_dev_cache.json": "cache/models/models_dev.json",
    "models_dev_cache.etag": "cache/models/models_dev.etag",
    "provider_models_cache.json": "cache/models/provider.json",
    "ollama_cloud_models_cache.json": "cache/models/ollama_cloud.json",
    "context_length_cache.yaml": "cache/models/context_length.yaml",
    # Seven `cache/models` catalog files, rows here so resolver, migration and
    # validator share one mechanism; `SUBCATEGORIES` adds only the grouping.
    # Upstream 84a7817 carries both model-metadata caches via
    # ``agent/model_metadata.py::_cache_file`` (openrouter :217, endpoint :249),
    # which resolves <home>/cache/<name>; our contract keeps both in cache/models.
    "openrouter_model_metadata.json": "cache/models/openrouter_model_metadata.json",
    "endpoint_model_metadata.json": "cache/models/endpoint_model_metadata.json",
    "reasoning_caps.json": "cache/models/reasoning_caps.json",
    "nous_recommended_cache.json": "cache/models/nous_recommended_cache.json",
    "model_catalog.json": "cache/models/model_catalog.json",
    "openrouter_curated_catalog.json": "cache/models/openrouter_curated_catalog.json",
    "router_catalog.json": "cache/models/router_catalog.json",
    # Credential-adjacent: `oauth_heal_clean.json` names the credential stores'
    # paths, inside a category published as safe to delete.
    "oauth_heal_clean.json": "cache/oauth_heal_clean.json",
    "plugin_toolset_keys.json": "cache/plugin_toolset_keys.json",
    "schema_columns.json": "cache/schema_columns.json",
    # Fork-only: no literal or dynamic writer in upstream 84a7817; our fork's
    # tools/registry.py:183 resolves it through get_hermes_cache_path().
    "tool_discovery_cache.json": "cache/tool_discovery_cache.json",
    # Local measurements keyed by endpoint, not provider catalogs, so they stay
    # loose in `cache/` rather than joining the `cache/models` grouping. Upstream
    # 84a7817 writes it through _cache_file() (agent/model_metadata.py:202) at
    # <home>/cache/, the same loose cache spelling our contract uses.
    "local_endpoint_probes.json": "cache/local_endpoint_probes.json",
    "image_token_costs.json": "cache/image_token_costs.json",
    # Extensionless, so `merge_tree` merges each as a unit -- `browser-use` holds a
    # locked SQLite store, and interleaving two by timestamp would corrupt it.
    "browser-use": "cache/browser-use",
    "terminal": "cache/terminal",
    "sticker_cache.json": "state/sticker_cache.json",
    "processes.json": "state/processes.json",
    "channel_directory.json": "state/channel_directory.json",
    "channel_aliases.json": "state/channel_aliases.json",
    "gateway_state.json": "state/gateway_state.json",
    "gateway_voice_mode.json": "state/gateway_voice_mode.json",
    # Unpinned: each row's reader has a new->legacy ladder (named in trailing comments).
    "state.db": "state/state.db",  # ``hermes_state._STATE_DB_CANDIDATES``
    ".env": "state/.env",  # ``hermes_constants._ENV_FILE_CANDIDATES``
    "auth.json": "state/auth.json",  # ``hermes_cli.auth._AUTH_STORE_CANDIDATES``
    # Gateway liveness/shutdown evidence under `state/`, joinpath-spelled off the
    # home: declaring the names means one resolution instead of a respelling.
    "gateway.heartbeat": "state/gateway.heartbeat",
    "gateway.lifecycle.json": "state/gateway.lifecycle.json",
    "gateway.start-attestation.json": "state/gateway.start-attestation.json",
    "gateway.pid": "runtime/gateway.pid",
    "gateway.lock": "runtime/gateway.lock",
    ".backup.lock": "runtime/backup.lock",
    ".mcp-discovery.lock": "runtime/mcp-discovery.lock",
    ".sync.lock": "runtime/sync.lock",
    "gateway-starts.log": "logs/gateway-starts.log",
    # Fork-only: no literal or dynamic writer in upstream 84a7817; our fork's
    # cli_chat_turn_mixin.py:435 and cli_tui_mixin.py:1522 resolve it through
    # get_hermes_home_path(..., category="logs").
    "interrupt_debug.log": "logs/interrupt_debug.log",
    # Gateway diagnostics opened as `<log_dir>/<name>`: `gateway.log` from
    # `setup_logging(mode="gateway")`, `gateway.error.log` launchd's stderr (macOS).
    "gateway.log": "logs/gateway.log",
    "gateway.error.log": "logs/gateway.error.log",
    # `gateway_faulthandler.log` and `gateway-stdio.log` are Windows sidecars for
    # windowless launchers, where `sys.stderr` is None and stray output is lost.
    "gateway-exit-diag.log": "logs/gateway-exit-diag.log",
    "gateway-shutdown-watchdog.log": "logs/gateway-shutdown-watchdog.log",
    "gateway_faulthandler.log": "logs/gateway_faulthandler.log",
    "gateway-stdio.log": "logs/gateway-stdio.log",
    # A RENAME, not an identity row: the destination differs, so a root copy stays
    # reportable as `misplaced` instead of being exempted.
    "pending_messages": "pending-messages",
    "plugin-update-checks": "cache/plugin-update-checks",
    "sandboxes": "runtime/sandboxes",
    "terminal-sessions": "runtime/terminal-sessions",
    "spawn-trees": "runtime/spawn-trees",
    "bot-desktop": "runtime/bot-desktop",
    # Ten `platforms/` rows: the profile pass relocates a root copy into the
    # category. NOT here: `bot_relay` -- its only reader resolves the DATA row.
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
    # Per-user Google OAuth files declared IN PLACE: every writer joins the root
    # spelling, so relocating would chase files the writers re-create there.
    "google_chat_user_token.json": "google_chat_user_token.json",
    "google_chat_user_oauth_pending.json": "google_chat_user_oauth_pending.json",
    "google_chat_user_client_secret.json": "google_chat_user_client_secret.json",
    "google_client_secret.json": "google_client_secret.json",
    "google_oauth_pending.json": "google_oauth_pending.json",
    "honcho.json": "state/memory/honcho.json",
    "mem0.json": "state/memory/mem0.json",
    ".update_check": "state/update_check",
    ".hermes_history": "state/history",
    "moa-traces": "cache/moa-traces",
    "telemetry": "state/telemetry",
    # `.gateway-launchd-unsupported`: macOS-only receipt that launchd cannot
    # supervise this host; state about the current boot, so `state/`.
    ".gateway-launchd-unsupported": "state/.gateway-launchd-unsupported",
    # `gateway_migration.json`: manifest of an unfinished standalone->multiplex
    # migration, read on re-run to resume; losing it costs parked-profile state.
    "gateway_migration.json": "state/gateway_migration.json",
    # `checkpoints` is not an identity row: `backups/checkpoints` makes it a
    # relocation, moved whole as one unit -- an interleaved store is incomplete.
    "checkpoints": "backups/checkpoints",
    "memories": "memories",
    # Bundled-skills opt-out marker: `get_hermes_home_path` honours a ROOT copy, so
    # an unmigrated home keeps its opt-out.
    ".no-bundled-skills": "skills/.no-bundled-skills",
    "skills": "skills",
    "plugins": "plugins",
    "cron": "cron",
    "hooks": "hooks",
    "logs": "logs",
    "sessions": "sessions",
    "backups": "backups",
    # RENAME into `backups`, pointing at the category ROOT (not
    # `backups/state-snapshots`): a root copy stays `misplaced`, and the whole
    # snapshot moves as one unit.
    "state-snapshots": "backups",
    "lsp": "lsp",
    "desktop": "desktop",
    # Per-profile by construction: `hermes_service_roots` classifies ownership by
    # this literal path, so a shared dir would let one profile delete another's.
    "gateway-service": "gateway-service",
    "skins": "skins",
    "pets": "pets",
    "assets": "assets",
    "pastes": "pastes",
    "pending": "pending",
    # Three `name -> name` rows for categories that never relocate: each reader
    # resolves a bare literal off the home. Do not add a placement row.
    "workspace": "workspace",
    "home": "home",
    ".curator_backups": ".curator_backups",
    "scripts": "scripts",
    "platforms": "platforms",
    "cache": "cache",
    "state": "state",
    "runtime": "runtime",
    "vault": "vault",
    # Upstream 84a7817 entities placed by OUR contract (mig-states-new-entities):
    # credentials, tokens and durable state go to state/; regenerable caches go to
    # cache/; per-platform stores go to platforms/; per-plugin storage goes to
    # state/ (not under plugins/, which the loader scans for plugins).
    ".op.env": "state/.op.env",
    "proxy_token": "state/proxy_token",
    "browser-profile": "state/browser-profile",
    # A real Chromium profile (Cookies, Login Data); credential store, not ephemeral runtime.
    "chrome-debug": "state/chrome-debug",
    "browser_auth": "state/browser_auth",
    "browser-profiles": "state/browser-profiles",
    "browser_profiles": "state/browser_profiles",
    "webapp": "state/webapp",
    "mcp-tokens": "state/mcp-tokens",
    "downloads": "cache/downloads",
    "a2a_conversations": "platforms/a2a/conversations",
    "plugin-data": "state/plugin-data",
    "skill-bundles": "state/skill-bundles",
    "relay-plugins.toml": "state/relay-plugins.toml",
    "runs_idempotency.db": "state/runs_idempotency.db",
    "webhook_subscriptions.json": "state/webhook_subscriptions.json",
    ".anthropic_oauth.json": "state/.anthropic_oauth.json",
    "auth": "state/auth",
    "bws_cache.json": "cache/bws_cache.json",
    "bws_cache.enc.json": "cache/bws_cache.enc.json",
    "op_cache.json": "cache/op_cache.json",
    "photon-sidecar.json": "runtime/photon-sidecar.json",
    "dashboard-themes": "state/dashboard-themes",
    "dashboard_auth": "state/dashboard_auth",
    "weixin": "platforms/weixin",
    ".copilot_jwt.json": "state/.copilot_jwt.json",
    "teams_pipeline_store.json": "platforms/teams/pipeline_store.json",
    "npmrc": "state/npmrc",
    "proxy": "state/proxy",
    "backend_migration": "state/backend_migration",
    "backend_migration.json": "state/backend_migration.json",
    "gateway-connections.json": "state/gateway-connections.json",
    "gateway-connection-tokens.json": "state/gateway-connection-tokens.json",
    "hermes_state.db": "state/hermes_state.db",
    # Desktop app inventory: our contract keeps desktop stamps in profile cache/.
    "desktop-installed-apps.json": "cache/desktop-installed-apps.json",
}

DATA_ROOT_ENTRIES: dict[str, str] = {
    "kanban.db": "kanban/kanban.db",
    "shared-state.db": "shared/shared-state.db",
    # `spawn-ledger.json`: both readers resolve one file off the data root and
    # neither enumerates profiles; each entry names its spawning profile.
    "spawn-ledger.json": "state/spawn-ledger.json",
    # Update memo, one file per INSTALLATION (filename = the install id), keyed on
    # (root, head, origin, branch, channel...); `home` is deliberately not a key.
    "source-checks": "cache/source-checks",
    "bot_relay": "platforms/relay",
    # TUI theme boot cache: a hint the next launch replays, never an authority.
    "tui-theme-boot.json": "state/tui-theme-boot.json",
    # `.backup.lock`: a literal guarding a whole-home operation, advisory and
    # meaningless once the holder is gone, so it may move to `state/`.
    ".backup.lock": "state/.backup.lock",

    "profiles": "profiles",
    "kanban": "kanban",
    "shared": "shared",
    "platforms": "platforms",
    "logs": "logs",
    # A row rather than a second-level grouping: eleven owners need the whole path.
    # Relocatable so a stale root copy reports `misplaced` instead of being stranded.
    "update_receipts": "logs/update_receipts",
    # The category identity row: declared so a reader sees it as declared. Every
    # reader resolves a bare literal, so a destination would claim unseen code.
    "desktop-plugins": "desktop-plugins",
    "cache": "cache",
    "state": "state",
    "runtimes": "runtimes",
    "models": "models",
    "cloud_install_accounts.json": "shared/cloud_install_accounts.json",
}

# Every row here is `name -> name`: nothing on the install root relocates -- owners
# spell bare literals, and an unaccounted name reports as `undeclared`.
INSTALL_ROOT_ENTRIES: dict[str, str] = {
    # Per-install identity (`hermes_cli.install_identity`), read by every profile.
    "install_id": "install_id",
    # The installer that REBUILDS this tree -- beside the tree it owns, not in a category.
    "hermes-setup.exe": "hermes-setup.exe",
    "electron-main.mjs": "electron-main.mjs",
    # All three owners (`paths.rs::bootstrap_cache_dir`, `bootstrapCacheDir` in TS,
    # the installer) join the bare name onto the install root -- keep it there.
    "bootstrap-cache": "bootstrap-cache",
    # Category identity rows, in `INSTALL_CATEGORIES` order.
    "hermes-agent": "hermes-agent",
    ".agents": ".agents",
    "bin": "bin",
    "tools": "tools",
    "installs": "installs",
    "cache": "cache",
    "logs": "logs",
    "install-stamp.json": "install-stamp.json",
    ".bytecode-fingerprint": ".bytecode-fingerprint",
    ".web_ui_build.lock": ".web_ui_build.lock",
}

_ROOT_ENTRIES: dict[str, dict[str, str]] = {
    PROFILE: PROFILE_ROOT_ENTRIES,
    DATA: DATA_ROOT_ENTRIES,
    INSTALL: INSTALL_ROOT_ENTRIES,
}

# Names that MUST stay at the home root, never moved. A name earns a place only if not
# every reader is in this tree: identity detection, a non-Python owner reading the root
# at a fixed path, a cross-process handshake, or location-as-meaning (path length).
PROFILE_IDENTITY_FILES: tuple[str, ...] = (
    "config.yaml", "SOUL.md",
    "profile.yaml",

    # PINNED: location follows path LENGTH -- `state/` (+6 bytes) pushes homes past
    # `_MAX_UNIX_PATH` into the fallback, whose only record is `gateway.sock.path`.
    "gateway.sock", "gateway.sock.path",

    # Two 60s handshake markers between live processes: the target may already be
    # running, so there is no "repoint both", and a missed marker reads as a crash.
    ".gateway-planned-stop.json", ".gateway-takeover.json",
)

# Data-root pinned names: identity detection and the sticky `active_profile`, then the
# update marker and mutex, read at the root by non-Python owners.
DATA_ROOT_IDENTITY_FILES: tuple[str, ...] = (
    # `active_profile`: read at the ROOT, and must NOT also appear in
    # `DATA_ROOT_ENTRIES` under `state/` -- two spellings cannot both be true.
    "MIGRATED_TO_PROFILES_DEFAULT.md", "active_profile",
    # `auth.json`: machine-wide credential store, held at the root; the ADJACENT
    # `auth.lock` below is derived from it.
    "auth.json",
    # Update concurrency guard + desktop sidecar mutex, PINNED: nine owners in Rust,
    # TypeScript, PowerShell and bash resolve the data root, and cannot be repointed.
    ".hermes-update-in-progress", ".hermes-update-in-progress.mutex",
    # Local-patch marker read at the data/root spelling by the update skill and
    # hermes_cli.update_cmd_fleet_localpatch.root_marker_path(); the profile copy
    # is contract-placed at state/local-patches.stamp.
    "local-patches.stamp",
)

_IDENTITY_FILES: dict[str, tuple[str, ...]] = {
    PROFILE: PROFILE_IDENTITY_FILES,
    DATA: DATA_ROOT_IDENTITY_FILES,
    # Install root pins nothing: no name here meets the pin test, and the
    # installer-placed names are declared in place in `INSTALL_ROOT_ENTRIES`.
    INSTALL: (),
}

# Names Hermes WRITES at the root for a person or machine editor to read; no code
# reads them back -- a third bucket, neither identity files nor unmanaged entries.
DATA_ROOT_MARKERS: tuple[str, ...] = (
    # Written by `write_layout_receipt` only when a run moved something. NOT a
    # convergence marker: nothing branches on it, so deleting it costs only history.
    "MIGRATED_TO_LAYOUT_CONTRACT.md",
)

_MARKERS: dict[str, tuple[str, ...]] = {
    PROFILE: (),
    DATA: DATA_ROOT_MARKERS,
    # `.machine-root-migrated.json` is machine bookkeeping: `UNMANAGED_ENTRIES`, not a marker.
    INSTALL: (),
}


# Categories a profile MAY hold as a LINK to one shared tree (`<data root>/shared/<category>`)
# instead of its own. DECLARED, NOT MANAGED: nothing here creates, repairs or resolves
# a link, and no consumer may start doing so from this table.
SHARED_CATEGORY_LINKS: dict[str, str] = {
    # npm staging tree (`node_modules` + `bin/`), identical for every profile.
    "lsp": "shared/lsp",
    # The mascot store: one directory per slug, all of them the same downloads for everyone.
    "pets": "shared/pets",
}


@dataclass(frozen=True)
class DerivedEntry:
    """A name the filesystem derives from a declared entry: ``base + prefix + "*" + suffix``.

    ``category is None`` means ADJACENT (never relocated); ``replaces_suffix`` matches the
    base's stem + ``suffix``; ``dot_prefixed`` matches a leading dot before the anchor.
    """

    base: str
    prefix: str
    suffix: str
    category: str | None
    replaces_suffix: bool = False
    dot_prefixed: bool = False

# Names the filesystem DERIVES from a declared entry (SQLite `-wal`, a `.<kind>.lock`, the
# updater's `.bak`) that a literal table cannot list. Match order is contract: first match
# wins, ADJACENT rows first. Every row is checked against the home ROOT listing only.
_DERIVED_ENTRIES: dict[str, tuple[DerivedEntry, ...]] = {
    PROFILE: (
        # ADJACENT: SQLite resolves `-wal`/`-shm`/`-journal` against the exact database
        # path, so they stay beside `state.db` wherever it resolves.
        DerivedEntry("state.db", "", "-wal", None),
        DerivedEntry("state.db", "", "-shm", None),
        DerivedEntry("state.db", "", "-journal", None),
        # ADJACENT: `auth_path.with_suffix(".lock")` -- one derivation site serves profile,
        # global-root and write-through stores, so the lock follows wherever `auth.json` goes.
        DerivedEntry("auth.json", "", ".lock", None, replaces_suffix=True),
        # RELOCATABLE: admission locks guard work, not data, and do not resolve against
        # the database path.
        DerivedEntry("state.db", "", ".lock", "state"),
        DerivedEntry("state.db", "", ".bak", "backups"),
        # RELOCATABLE: the writer COPIES (`shutil.copy2`) and the rollback walks the
        # returned mapping, so config's own directory keeps its atomicity.
        DerivedEntry("config.yaml", ".bak-", "", "backups"),
        # SQLite sidecars for the new run-idempotency and legacy state DB rows.
        DerivedEntry("runs_idempotency.db", "", "-wal", None),
        DerivedEntry("runs_idempotency.db", "", "-shm", None),
        DerivedEntry("runs_idempotency.db", "", "-journal", None),
        DerivedEntry("hermes_state.db", "", "-wal", None),
        DerivedEntry("hermes_state.db", "", "-shm", None),
        DerivedEntry("hermes_state.db", "", "-journal", None),
        # Proxy token staging copy `.proxy_token.<random>.tmp` stays beside the token.
        DerivedEntry("proxy_token", "", ".tmp", None, dot_prefixed=True),
        # Saved gateway connection stores leave `<store>.json.<copy>` sidecars beside
        # the base; adjacent so they follow wherever the base lands.
        DerivedEntry("gateway-connections.json", ".", "", None),
        DerivedEntry("gateway-connection-tokens.json", ".", "", None),
    ),
    # No ADJACENT SQLite rows here: both data DBs are relocatable, so `-wal`/`-shm` follow
    # them. The kanban locks DO stay adjacent -- several DBs share a root, each lock named
    # after its own, and a lock flocking a database nobody opens guards nothing.
    DATA: (
        # One row for both kinds: the middle segment is the lock's own discriminator.
        DerivedEntry("kanban.db", "", ".lock", None),
        # ADJACENT, as on the profile side: `_auth_store_lock` derives it from the
        # data-root `auth.json`.
        DerivedEntry("auth.json", "", ".lock", None, replaces_suffix=True),
    ),
    # ADJACENT: the install-id guard is worthless anywhere but beside what it guards, and
    # the base never moves. `dot_prefixed` because the writer spells a literal `.install_id.lock`.
    INSTALL: (
        DerivedEntry("install_id", "", ".lock", None, dot_prefixed=True),
    ),
}

# Names that may sit at a root without being Hermes's to classify: the data root is often
# the operator's own VCS repo (`.git` is not a violation).
UNMANAGED_ENTRIES: dict[str, tuple[str, ...]] = {
    # `.migrated-from-root.json` is ours but deliberately unmanaged: skipped, never a
    # failure, and the ROOT spelling is what the writer and its reader honour.
    PROFILE: (".git", ".gitignore", ".gitattributes", ".migrated-from-root.json"),
    DATA: (".git", ".gitignore", ".gitattributes", ".machine-root-migrated.json"),
    # No git names: the repo is one level DOWN (`hermes-agent/.git`). `.pytest_cache` and
    # the operator's `AGENTS.md` are named here rather than special-cased in the validator.
    INSTALL: (".machine-root-migrated.json", ".pytest_cache", "AGENTS.md", ".beads", ".beads.gate.lock"),
}

@dataclass(frozen=True)
class RetiredPath:
    """A ``<category>/<name>`` path the operator has RETIRED: presence expected, not a failure.

    Naming it turns a ``shadow`` report into ``retired``; nothing merges, moves or removes it.
    ``since`` is an ISO date, not a timestamp.
    """

    path: str
    reason: str
    since: str

#: Retired paths per side, spelled relative to that side's root (``state/runtime``).
#: EMPTY ON PURPOSE: what becomes of the three unreconciled pairs is the operator's call.
RETIRED_LAYOUT_PATHS: dict[str, tuple[RetiredPath, ...]] = {
    PROFILE: (),
    DATA: (),
    INSTALL: (),
}

# The ``get_hermes_dir(new_subpath, old_name)`` pairs the codebase already knows, as a
# contract copy: the validator proves no call site invents a pair undeclared here, and a
# future rename is a one-line change instead of a grep.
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

# Top-level dirs a fresh home is created with, in creation order. Not every category is
# scaffolded (materialising a path nothing writes is noise): see _LAZY_CATEGORIES.
_SKELETON_DIRS: dict[str, tuple[str, ...]] = {
    PROFILE: (
        "sessions", "logs", "memories", "skills", "plugins", "cron", "hooks",
        # `skins` is scaffolded because a hand-written skin needs its dir; `backups` is
        # not -- it is a destination Hermes copies to, so the first backup is its content.
        "skins",
        # `pets` scaffolded like `skins`: `installed_pets` admits any `pets/` dir with a
        # usable spritesheet, so hand-authored mascots behave like installed ones.
        "pets",
    ),
    # Six of eight data categories; `runtimes`/`models` are lazy below.
    DATA: ("profiles", "kanban", "shared", "state", "cache", "platforms"),
    # Install root is in NEITHER partition: the installer lays the whole tree down in one
    # pass on install, so scaffolding here would create dirs nothing writes.
    INSTALL: (),
}

# The other half of the partition: categories created on first write, never scaffolded.
# Each reason below names the category's first writer.
_LAZY_CATEGORIES: dict[str, dict[str, str]] = {
    PROFILE: {
        "state": "gateway status, queues, heartbeats -- the first run writes them",
        "runtime": "pid/lock/sandbox files appear on the first spawn, never before",
        "cache": "model catalogs and tool spill: written on first use, safe to wipe",
        "pending-messages": "outbound messages buffered by a shutdown that has not happened",
        "pastes": "a debug paste exists only once something has pasted",
        "composer-pastes": "the desktop app's first large-text paste (composer-paste.ts mkdirs it)",
        "pending": "a staged memory or skills write exists only once one has been proposed",
        "backups": "the first backup, pre-update archive, quick snapshot or /rollback turn writes it",
        "desktop": "the desktop app creates its own on launch, not the CLI",
        "gateway-service": "generated when a service is installed, not before",
        "gateway": "the first dead-target, restart-loop or Discord recovery write",
        "lsp": "the first language-server install writes it",
        "platforms": "the first platform adapter writes its pairing/session state",
        "scripts": "user-authored alongside cron jobs; created by the user, not scaffolded",
        # In-place categories are LAZY even though `_PROFILE_DIRS` scaffolds all three at
        # profile CREATE: an empty dir handed to a plugin is not a promised category.
        "workspace": "the google_meet plugin's first node registry or meeting write",
        "home": "the first container-backed tool subprocess that needs a HOME to persist under",
        ".curator_backups": "the first skill-ledger append that stores a blob",
        "vault": "the first credential saved (hermes vault add, the Desktop dialog, or a vault-save prompt)",
        "assets": "the first profile avatar set through the desktop/TUI",
    },
    DATA: {
        "runtimes": "a runtime is downloaded by an install the user asked for",
        "models": "model weights are downloaded by an install the user asked for",
        # `backups` is a destination Hermes COPIES to: scaffolding an empty recovery dir
        # in every fresh data root teaches operators to look where nothing is.
        "backups": "the first full archive or quick snapshot writes it",
        "desktop-plugins": "the desktop app resolving its app-level plugin root on launch (fs-ipc.ts desktopPluginsRoot)",
        "logs": "the first update or pm receipt an updater run writes",
    },
    INSTALL: {},
}


def _require_side(side: str) -> None:
    if side not in _SIDES:
        raise ValueError(f"Unknown Hermes home side {side!r}; expected one of {', '.join(_SIDES)}.")


def sides() -> tuple[str, ...]:
    """Every declared side, in declaration order; ask this instead of hardcoding two."""
    return _SIDES


def categories(side: str) -> tuple[Category, ...]:
    """The declared :class:`Category` rows of *side*, in declaration order."""
    _require_side(side)
    return _CATEGORIES[side]


def category_names(side: str) -> tuple[str, ...]:
    """Top-level directory names declared for *side*, in declaration order."""
    return tuple(category.name for category in _CATEGORIES[side])


def root_entries(side: str) -> dict[str, str]:
    """Home-root entry -> category-relative home for *side*."""
    return dict(_ROOT_ENTRIES[side])


def identity_files(side: str) -> tuple[str, ...]:
    """Names PINNED to the home root of *side* — never relocated, with the reason at the row."""
    return _IDENTITY_FILES[side]


def retired_paths(side: str) -> tuple[RetiredPath, ...]:
    """Paths of *side* the operator has retired — reported by the validator, never enforced."""
    _require_side(side)
    return RETIRED_LAYOUT_PATHS[side]


def markers(side: str) -> tuple[str, ...]:
    """Names Hermes writes at the home root of *side* to be read by a person, not by code."""
    _require_side(side)
    return _MARKERS[side]


def is_marker(side: str, name: str) -> bool:
    """True when *name* is a declared marker of *side* — declared, and read by nothing."""
    _require_side(side)
    return name in _MARKERS[side]


def classify(side: str, name: str) -> tuple[str, str] | None:
    """Return ``(category, path_within_home)`` for a home-root entry, or ``None``.

    Resolution order: identity file, then declared category, then declared root entry --
    a pinned name must never be relocated by a placement row.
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

    ``category is None`` means ADJACENT. A ``None`` return means not derived at all.
    """
    _require_side(side)
    for entry in _DERIVED_ENTRIES[side]:
        anchor = entry.base.rsplit(".", 1)[0] if entry.replaces_suffix else entry.base
        head = ("." if entry.dot_prefixed else "") + anchor + entry.prefix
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

    Same order/dedup contract as :func:`undeclared_entries`, kept separate so a report
    can distinguish "not ours to judge" from "a real violation".
    """
    _require_side(side)
    unmanaged: list[str] = []
    for name in names:
        if is_unmanaged(side, name) and name not in unmanaged:
            unmanaged.append(name)
    return tuple(unmanaged)


def undeclared_entries(side: str, names: Iterable[str]) -> tuple[str, ...]:
    """Entries of *names* that no table accounts for, in input order, deduplicated.

    Unmanaged names, derived names and DECLARED MARKERS are accounted for and skipped,
    so a caller gets real violations. Inventory order is preserved.
    """
    _require_side(side)
    declared = set(_IDENTITY_FILES[side]) | {c.name for c in _CATEGORIES[side]} | set(_ROOT_ENTRIES[side])
    undeclared: list[str] = []
    for name in names:
        if name in declared or name in undeclared:
            continue
        if is_unmanaged(side, name) or is_marker(side, name) or classify_derived(side, name) is not None:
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
