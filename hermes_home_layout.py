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

Three sides, because there are three roots and they hold different things:

* the **profile side** is one profile home — ``hermes_constants.get_hermes_home()``
* the **data side** is the data root holding every profile —
  ``hermes_constants.get_default_hermes_root()``
* the **install side** is the install root holding the checkout this process runs
  from and its machine-wide payload — ``hermes_constants.get_install_root_dir()``

The install side is the odd one out and its tables say so where it matters: it holds
nothing a user keeps, it is recreated by the installer rather than by a bootstrap
that runs on a config load, and the only non-disposable thing in it that is not code is
``.agents/`` — a directory a human writes skills into, sitting inside a tree the
installer owns. That is worth a person's decision rather than a table's, and
:func:`sides` exists so every consumer asks the same question instead of hardcoding
two.

Consumers: ``get_hermes_dir()``, the directory skeletons, the published contract doc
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
    # NOT disposable: `state` is MIXED. Pid/lock/queue rows are disposable, but
    # projects.db, verification_evidence.db, memory_store.db and response_store.db
    # are only copies -- nothing mirrors them (backup snapshots *.db via
    # sqlite3.backup(), not by archiving the file). Deleting `state` loses them
    # irrecoverably.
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
    Category("hooks", "User hooks.", False),
    # ``checkpoints`` used to be a category of its own. It is not any more, and the reason is
    # the same one that dissolved ``state-snapshots`` above: a /rollback shadow store is a copy
    # kept so a previous state can be recovered, which is the whole of what ``backups`` is, and
    # nothing about the copy distinguished it. Two categories holding the same idea is two
    # directories the operator has to learn, and here the split cost something measurable -- the
    # checkpoint store is by far the largest tree on a real profile, so it was the one a full
    # ``hermes backup`` most wanted to prune, and ``backups`` is the prune root. A store
    # outside it inherited the wrong retention story.
    #
    # NOT a rename of a FILE either: it is a directory of git internals, moved as a unit.
    # ``hermes_home_layout_deep.Subcategory`` carries the declaration for ``backups/checkpoints`` so
    # the destination is named by the contract rather than inferred, and the row in
    # :data:`PROFILE_ROOT_ENTRIES` keeps the home-root spelling reportable as ``misplaced`` on a
    # home the migration has not reached -- the ``pending_messages`` argument, one level down.
    # ``state-snapshots`` used to be a category of its own, one level up from here. It is not
    # any more, and the reason is that it was not a different KIND of thing: a pre-update quick
    # snapshot is a copy kept so a previous state can be recovered, which is the whole of what
    # ``backups`` is, and nothing about the copy distinguished it. Two directories holding the
    # same idea is one directory the operator has to learn, and the split bought nothing -- the
    # full-archive writer already prunes by name prefix and the snapshot pruner already skips
    # anything that is not a snapshot, so the two retention policies could not collide even
    # while they lived apart.
    #
    # This is the same destination the ``state.db``-derived ``.bak`` row above already carries
    # (``DerivedEntry("state.db", "", ".bak", "backups")``), and reusing that spelling is the
    # point: a second one would have put a backup artefact under a category whose declared
    # purpose had to be rewritten to mention it.
    # Disposable, which it was not declared to be. This is a REGENERABLE staging tree, not
    # author content: ``agent.lsp.install.try_install`` -> ``_install_npm`` runs
    # ``npm install --prefix <home>/lsp`` (and a Go recipe stages through ``GOBIN`` into the
    # same tree), so the named step that rebuilds it is a command, not an act of authorship.
    # Measured on this machine: 36.9 MB, 7525 files, containing exactly ``pyright`` and
    # ``yaml-language-server`` -- the two npm recipes and nothing else, no user data anywhere
    # in it. ``website/docs/user-guide/features/lsp.md`` already says the staging dir is fully
    # Hermes-owned and is removed on a profile reset, so the old claim contradicted the docs
    # as well as the installer.
    #
    # Three caveats, one line each, because "disposable" is a licence to delete and the
    # operator should know what it costs:
    #   * with ``lsp.install_strategy`` set to ``manual`` or ``off``, ``try_install`` only
    #     PROBES for an existing binary, so deleting the tree is permanent -- nothing reinstalls
    #     it, and the profile has no language servers until the user installs them.
    #   * with ``lsp.package_manager`` set to ``pnpm`` or ``yarn`` and that manager not
    #     installed, ``_install_npm`` fails closed rather than falling back to npm, so a
    #     re-install is not guaranteed either; it is a supply-chain policy, not an oversight.
    #   * a re-install costs 36 MB of download INSIDE the LSP warmup timeout, so the first
    #     editor open after a wipe can time out where it used to succeed. That is a latency
    #     cost, not data loss -- but it is the cost an operator is choosing.
    Category("lsp", "Regenerable npm staging tree for language servers: node_modules plus the linked binaries in bin/.", True),
    Category("desktop", "Desktop app per-profile state.", False),
    Category("gateway-service", "Generated service wrappers (gateway.cmd/.vbs).", False),
    Category("skins", "User skins.", False),
    Category("pets", "Pet mascots: one directory per slug holding pet.json and its spritesheet, plus cached thumbnails.", False),
    # `assets` writer (`profiles.set_asset`) spells `<home>/assets/avatar.<ext>`
    # literally (png/jpg/webp, atomic replace) -- declared in place. NOT disposable:
    # the file is the only copy of a user-uploaded avatar.
    Category(
        "assets",
        "Profile display assets managed through the desktop/TUI: avatar images as "
        "assets/avatar.<png|jpg|webp>, written atomically by the profiles.set_asset RPC.",
        False,
    ),
    Category("pastes", "Debug pastes and pending pastes.", True),
    # DECLARED IN PLACE, not moved under ``pastes/``, and the reason is not tidiness: the
    # directory is Desktop's staging area for large plain-text pastes, and its path is part of a
    # promise two other subsystems make. ``agent/context_references.py::_resolve_path`` admits an
    # ``@file:`` attachment outside the chat's cwd ONLY from ``<home>/composer-pastes``, and
    # ``tools/credential_files.py`` mounts that same spelling into remote sandboxes (#110174).
    # A relocation row would also break every already-persisted message whose ref spells the old
    # path, and the migration policy rescues rather than rewrites history. So the contract records
    # the name where the writers put it; the two paste categories are distinct payloads --
    # ``pastes/`` is the CLI/TUI debug-paste ledger, this one is Desktop's attachment staging.
    Category(
        "composer-pastes",
        "Desktop's staged large text pastes: composer-pastes/pasted_content_*.txt, written by "
        "apps/desktop/electron/composer-paste.ts and attached as @file:.",
        True,
    ),
    # The purpose this replaced described a queue of submitters, and there is no such thing in
    # this tree. The one writer is ``tools/write_approval.py::stage_write``, and it writes
    # ``pending/<subsystem>/<id>.json`` for exactly two subsystems -- ``memory`` and ``skills``
    # -- holding STAGED CONTENT that is waiting for a person: ``/memory pending`` and
    # ``/skills pending`` review it, approve it, and the write is replayed. So this is
    # unreviewed AUTHORED TEXT sitting in a directory whose "Disposable: Yes" column used to
    # invite a wipe.
    #
    # That is lossy, and the loss is silent. On this machine
    # ``profiles/job-hunter/pending/memory/0ac2403a.json`` holds two hand-written memory
    # edits -- a reworded scope-boundary entry and a new presentation-expectation entry,
    # written by the background-review consolidation and never yet approved -- and the text in
    # that file exists nowhere else. Nothing regenerates it: the consolidation proposed it once,
    # and the proposal is the artifact. A reviewer who declines it has not recovered it either.
    # Hence ``False``, which also means a profile reset stops being a one-key operation while
    # this directory is non-empty, and that is the correct trade.
    Category(
        "pending",
        "Staged authored content awaiting /memory pending or /skills pending review: "
        "pending/<memory|skills>/<id>.json, each a proposed write nothing has applied yet.",
        False,
    ),
    Category("scripts", "User scripts referenced by cron and webhooks.", False),
    Category("pending-messages", "Outbound messages buffered during shutdown.", True),
    # The three below are DECLARED IN PLACE (no relocation row): each owner resolves
    # a bare `<home>/<name>` literal outside this table's vocabulary, so a placement
    # row would need every owner repointed first.
    # `workspace` is the google_meet plugin's tree (`<home>/workspace/meetings/`,
    # also a `_PROFILE_DIRS` extra). NOT relocated: it holds USER-AUTHORED trees the
    # plugin did not write and cannot re-create.
    Category(
        "workspace",
        "The user project tree plugins keep state under, currently "
        "workspace/meetings/ for the google_meet plugin. User-authored; never relocated.",
        False,
    ),
    # `home` is the back-compat HOME for tool subprocesses: hosts keep the real
    # HOME for credentials; containers get `{HERMES_HOME}/home`
    # (`hermes_constants.get_subprocess_home`, the one resolver).
    Category(
        "home",
        "Back-compat HOME for tool subprocesses (containers persist state here): "
        "hermes_constants.get_subprocess_home().",
        False,
    ),
    # `vault` (browser-autofill credential store: `vault.json.enc`, Fernet
    # `vault.key`, `.vault.lock`) -- declared in place: `VaultStore` resolves
    # `<home>/vault` literally. NOT disposable: only copy of credentials, nothing
    # regenerates a deleted item, payload unrecoverable without its key.
    Category(
        "vault",
        "Encrypted, profile-scoped credential vault for browser autofill: vault.json.enc "
        "(Fernet-encrypted items), vault.key, and the .vault.lock guard.",
        False,
    ),
    # `.curator_backups` is NOT the curator's snapshot dir
    # (`skills/.curator_backups/<utc>/skills.tar.gz`): the root holds `blobs/`, the
    # content-addressed skill-ledger store (`tools/skill_ledger.blobs_dir`).
    # Declared in place (both owners spell literal `<home>/...` paths); moving the
    # ledger under `skills/` would bury a live store in the pruned snapshot tree.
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
    # NOT disposable: installed third-party desktop plugins; no named command
    # rebuilds them. `desktopPluginsRoot()`'s `ensureDir` recreates only the EMPTY
    # root, so deleting the contents erodes installs silently (empty plugin list,
    # indistinguishable from never installed).
    # Declared at the DATA root, not per-profile: a desktop plugin extends the APP,
    # not an agent, and must stay loaded for every profile/gateway/machine
    # (`fs-ipc.ts`). Profile-scoped copies are legacy:
    # `migrateProfileScopedDesktopPlugins` renames them up here.
    Category(
        "desktop-plugins",
        "App-level desktop plugin root: one directory per installed desktop plugin, each with its "
        "materialized desktop half and .hermes-package.json. App-wide by construction — never "
        "profile-scoped. Installed third-party code; not regenerable.",
        False,
    ),
    # `shared` is cross-profile state (shared credential stores, shared state db).
    # It does NOT mean "never moved": the stores sit at the root via
    # `DATA_ROOT_IDENTITY_FILES`; a purpose forbidding relocation would be
    # contradicted by the first placement row.
    Category("shared", "Cross-profile state the user manages: the shared credential stores and the shared state database.", False),
    # NOT disposable: every snapshot here is the ONLY copy -- quick snapshots are
    # `sqlite3.backup()` copies (not mirrors), full archives are operator-recoverable
    # copies nothing replicates. "Copies of regenerable things" is not "regenerable".
    # Declared here, not under `kanban/`: writer (`backup._QUICK_SNAPSHOTS_DIR`,
    # `_PRE_UPDATE_BACKUPS_DIR`) and reader (`restore_quick_snapshot`) already agree
    # on this root-relative spelling. Relocating would require repointing all of
    # them, and manifests recorded under the other spelling would land outside the
    # directory the reader scans.
    Category(
        "backups",
        "Operator-recoverable copies at the data root: full pre-update and pre-migration "
        "archives, and quick snapshots of cross-profile state. Each is the only copy; "
        "nothing regenerates them.",
        False,
    ),
    Category("cache", "Regenerable cross-profile data. Safe to delete.", True),
    Category("state", "Cross-profile runtime state: the backup slot, install id and the TUI's boot hint.", True),
    # `logs` at the DATA root: `update_receipt`/`pm.receipt` write
    # `<data>/logs/update_receipts/` because an update spans every profile -- no
    # single profile home owns it. Desktop reads `latest.json` here; the per-profile
    # spelling is legacy, nothing writes it. Disposable like profile `logs/`.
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
    # NOT disposable: this is the CHECKOUT itself (`pm.paths` resolves
    # `<install root>/hermes-agent`) -- without it there is no install.
    Category("hermes-agent", "The source checkout this install runs. Not regenerable: it IS the install.", False),
    # The one install-side category a HUMAN writes into: Hermes' own skills live
    # inside an installer-owned tree. Declared HERE, not relocated under a profile:
    # no writer constructs that path, so moving it would put skills where nothing
    # looks. A reinstall wiping the install root takes them -- that decision belongs
    # to the install owner; the contract declares the category so the validator
    # reports it instead of calling the tree untidy.
    Category(".agents", "Hermes' own agent directory: user skills, plugins and agent state.", False),
    # NOT disposable: launcher shims on PATH. The installer recreates them, but
    # between deletion and reinstall `hermes` is off PATH -- every fixing command is
    # the missing one. "Regenerable, do not delete" is not `disposable`.
    Category("bin", "Installed launcher shims on PATH. Recreated by re-running the installer, not by deleting.", False),
    # Below this line everything is re-fetched or rebuilt, so the flag can be cheap.
    Category("tools", "Managed language runtimes (Python, Node) downloaded per install.", True),
    Category("installs", "Staged install payloads, one per resolved commit.", True),
    # NOT `scratch` here: scratch is PER-HOME. `get_scratch_dir()` resolves from
    # `get_hermes_home()`; `apply_scratch_tmp_env` re-derives TMPDIR/TMP/TEMP per
    # child off that child's own HERMES_HOME (keyed by `HERMES_SCRATCH_DIR`). So
    # `scratch/` is profile-side (`cache/scratch`). Per-home is correct: a shared
    # dir collides on fixed filenames, one profile's 24h pruner reaps another's LIVE
    # output, and the re-home mechanism would be dead code.
    # A shared dir also puts in-flight tool output inside a disposable category,
    # so wiping regenerable cache could strand a running process mid-write.
    # Per-home, the wipeable tree and the live temp tree are different trees. The empty install-side
    # `cache/scratch` is deleted, not declared: the validator reads the home root
    # only, and a row would re-assert the false machine-wide claim.
    Category("cache", "Install-side cache: partial downloads, uv cache and build stamps. Per-home scratch lives under each profile's cache/, not here.", True),
    # Machine diagnostics, deliberately NOT per-profile (install-wide `desktop.log`).
    Category("logs", "Machine diagnostics that belong to no single profile: desktop.log.", True),
)


_CATEGORIES: dict[str, tuple[Category, ...]] = {
    PROFILE: PROFILE_CATEGORIES,
    DATA: DATA_ROOT_CATEGORIES,
    INSTALL: INSTALL_CATEGORIES,
}

# Home-root entry -> category-relative home (forward slashes; first segment is
# the owning category).
PROFILE_ROOT_ENTRIES: dict[str, str] = {
    # NOT here: `.migrated-from-root.json` -- see `UNMANAGED_ENTRIES`. The file is
    # ours but unmanaged; the validator must not report it.
    "local-patches.stamp": "state/local-patches.stamp",
    ".skills_prompt_snapshot.json": "cache/prompt-snapshot.json",
    "models_dev_cache.json": "cache/models/models_dev.json",
    "models_dev_cache.etag": "cache/models/models_dev.etag",
    "provider_models_cache.json": "cache/models/provider.json",
    "ollama_cloud_models_cache.json": "cache/models/ollama_cloud.json",
    "context_length_cache.yaml": "cache/models/context_length.yaml",
    # Seven `cache/models` catalog files. They are rows here (not a second placement
    # table) so resolver, migration and validator share one mechanism;
    # `SUBCATEGORIES` adds only the GROUPING -- which rows belong together, and why.
    "openrouter_model_metadata.json": "cache/models/openrouter_model_metadata.json",
    "endpoint_model_metadata.json": "cache/models/endpoint_model_metadata.json",
    "reasoning_caps.json": "cache/models/reasoning_caps.json",
    "nous_recommended_cache.json": "cache/models/nous_recommended_cache.json",
    "model_catalog.json": "cache/models/model_catalog.json",
    "openrouter_curated_catalog.json": "cache/models/openrouter_curated_catalog.json",
    # Declared ahead of appearance (router provider catalog, same shape as the
    # six above) so the row is not written reactively when the file first appears.
    "router_catalog.json": "cache/models/router_catalog.json",
    # The NON-model half of `cache/`: names the code spells `<home>/cache/<name>`.
    # `oauth_heal_clean.json` (mode 0600) fingerprints the CREDENTIAL STORES and
    # names their paths -- credential-adjacent material inside a category published
    # as "safe to delete; nothing is lost" (`backup._KEPT_CACHE_SUBDIRS` already
    # carves subdirs back out). Declared here, not moved; recorded, not fixed.
    "oauth_heal_clean.json": "cache/oauth_heal_clean.json",
    "plugin_toolset_keys.json": "cache/plugin_toolset_keys.json",
    "schema_columns.json": "cache/schema_columns.json",
    "tool_discovery_cache.json": "cache/tool_discovery_cache.json",
    # Local measurements keyed by endpoint, NOT provider catalogs: ``local_endpoint_probes.json``
    # ("was this base_url reachable at time T") and ``image_token_costs.json`` ("what did this
    # model@host actually charge per image"). Both stay loose in ``cache/`` rather than joining
    # the ``cache/models/`` grouping (see hermes_home_layout_deep._SUBCATEGORIES): the grouping holds fetched catalogs
    # and capability metadata, and these two are learned locally by this process.
    "local_endpoint_probes.json": "cache/local_endpoint_probes.json",
    "image_token_costs.json": "cache/image_token_costs.json",
    # Rows because a subsystem `mkdir`s them on first use, and `merge_tree` merges
    # extensionless entries as a unit -- `browser-use` holds a locked SQLite store;
    # interleaving two by timestamp is the failure the unit rule prevents.
    "browser-use": "cache/browser-use",
    "terminal": "cache/terminal",
    # NOT here: `cache/.uv_self_update_stamp` -- dead 0-byte stamp, no writer or
    # reader in the tree. Recorded DEAD, not declared (a row with no writer asserts
    # futures) and not a `DerivedEntry` (no dotfile-in-category notion). Nothing
    # deletes it.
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
    # Gateway liveness/shutdown evidence under `state/`, spelled by code as
    # `joinpath` off the home -- the rows make them resolvable by NAME.
    # `gateway.heartbeat`: 30s off-loop RSS/MemAvailable sample
    # (`write_loop_heartbeat`), first half of the two-witness liveness probe --
    # staleness alone proves nothing (the write is off-loop); the loop-tick socket
    # confirms schedulability. `gateway.lifecycle.json`: durable termination-reason
    # sentinel (`lifecycle_ledger`) -- prior `phase=="running"` = unclean death;
    # heartbeat enriches it, so it is an INPUT to forensics. 
    # `gateway.start-attestation.json`: which PIDs a check vouched for, so a death
    # after the polling CLI exits is reported by the NEXT invocation; consumed across
    # a process boundary by the updater's cold-start resume (hence a generation).
    # The bytes were already in the right place; only the contract was blind to them.
    # Declaring them by name means a reader resolves the NAME once instead of
    # respelling the destination at each call site, where copies can each drift.
    # That is the difference this table exists to make for `joinpath`-spelled names.
    "gateway.heartbeat": "state/gateway.heartbeat",
    "gateway.lifecycle.json": "state/gateway.lifecycle.json",
    "gateway.start-attestation.json": "state/gateway.start-attestation.json",
    # NOT here: `spawn-ledger.json` is DATA-root state (`state/spawn-ledger.json`
    # in `DATA_ROOT_ENTRIES`) -- both readers (Desktop attach discovery, updater
    # orphan-proof) resolve one file off the data root and cannot enumerate
    # profiles. See that row.
    "gateway.pid": "runtime/gateway.pid",
    "gateway.lock": "runtime/gateway.lock",
    # NOT here: `auth.lock`, derived via `auth_path.with_suffix(".lock")`
    # (`_auth_store_lock`). Declared ADJACENT in `_DERIVED_ENTRIES[PROFILE]`: it
    # follows its base wherever the base resolves and must never be relocated
    # independently.
    ".backup.lock": "runtime/backup.lock",
    ".mcp-discovery.lock": "runtime/mcp-discovery.lock",
    ".sync.lock": "runtime/sync.lock",
    "gateway-starts.log": "logs/gateway-starts.log",
    "interrupt_debug.log": "logs/interrupt_debug.log",
    # Gateway diagnostics under `logs/`: opened as `<log_dir>/<name>`, invisible to
    # the contract until declared by name (hyphen/one-word spellings defeat a
    # `gateway.log` grep). `gateway.log`: component handler from
    # `hermes_logging.setup_logging(mode="gateway")`. `gateway.error.log`: launchd's
    # timestamped stderr sink (macOS only; systemd/Windows inherit their own).
    "gateway.log": "logs/gateway.log",
    "gateway.error.log": "logs/gateway.error.log",
    # `gateway-exit-diag.log` has TWO writers on purpose (CLI `_make_exit_diag` and
    # `lifecycle_ledger._append_exit_diag`): the death it explains may precede the
    # CLI recorder. `gateway-shutdown-watchdog.log`: faulthandler dump from the
    # hard-exit backstop, the only record of a wedged shutdown. Windows sidecars for
    # windowless launchers (`sys.stderr` is None): `gateway_faulthandler.log`
    # (SIGUSR2/stack dump), `gateway-stdio.log` (stray `print()`).
    "gateway-exit-diag.log": "logs/gateway-exit-diag.log",
    "gateway-shutdown-watchdog.log": "logs/gateway-shutdown-watchdog.log",
    "gateway_faulthandler.log": "logs/gateway_faulthandler.log",
    "gateway-stdio.log": "logs/gateway-stdio.log",
    # A RENAME into `pending-messages`, NOT an identity row: destination name
    # differs (`pending_messages` -> `pending-messages`), so a root copy is a home
    # the migration has not reached and the validator reports it `misplaced`;
    # `migrate_category_root(..., category="pending-messages")` relocates it.
    # Declaring it a category would exempt the root spelling from that check.
    "pending_messages": "pending-messages",
    "plugin-update-checks": "cache/plugin-update-checks",
    # NOT here any more: `source-checks` is a DATA `cache` row (memo is per
    # INSTALL, filename = install id, shared by every profile). Dropping the profile
    # row leaves per-profile copies behind SILENTLY: `check_home` reads the home
    # ROOT only (one `iterdir()`), so `<profile>/cache/source-checks/` is neither
    # `misplaced` nor `undeclared`, and nothing walks into categories (the `lsp`/
    # `pets` junctions are why). Nothing reads or moves them.
    "sandboxes": "runtime/sandboxes",
    "terminal-sessions": "runtime/terminal-sessions",
    "spawn-trees": "runtime/spawn-trees",
    "bot-desktop": "runtime/bot-desktop",
    # Ten `platforms/` rows: `platforms` is in
    # `layout_migration.RELOCATED_PROFILE_CATEGORIES`, so the profile pass moves a
    # root copy on the next run instead of reporting `misplaced` forever. Holds only
    # because every reader now resolves the contract row, not the root spelling.
    # NOT here: `bot_relay` -- nothing reads a per-profile `<profile>/bot_relay/`;
    # its only reader (`tools/bot_relay.relay_root`) resolves the DATA row (callers
    # climb to the data root first). Do not "restore" it from the DATA row.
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
    # Per-user Google OAuth files BESIDE the declared directories above. Undeclared
    # they are permanent `undeclared` failures the migration can never converge.
    # Declared IN PLACE (`name -> name`): every writer still joins the root spelling,
    # so relocation would make the pass move a file its writers recreate at the
    # root. Moving under `platforms/google_chat/` belongs with repointing the
    # writers (and deciding `_ROOT_CREDENTIAL_PATHS`, which has no rung here yet).
    "google_chat_user_token.json": "google_chat_user_token.json",
    "google_chat_user_oauth_pending.json": "google_chat_user_oauth_pending.json",
    "google_chat_user_client_secret.json": "google_chat_user_client_secret.json",
    "google_client_secret.json": "google_client_secret.json",
    "google_oauth_pending.json": "google_oauth_pending.json",
    "honcho.json": "state/memory/honcho.json",
    "mem0.json": "state/memory/mem0.json",
    # NOT here: `.hermes-update-in-progress` (+ `.mutex`) -- declared pinned on the
    # DATA side (`DATA_ROOT_IDENTITY_FILES`) because every non-Python owner resolves
    # the data root. See that row.
    ".update_check": "state/update_check",
    ".hermes_history": "state/history",
    "moa-traces": "cache/moa-traces",
    "telemetry": "state/telemetry",
    # Two `gateway*` names that DO relocate (unlike the pinned four below): every
    # reader/writer is in this tree, so repointing is a one-line change -- the test
    # the pinned names fail. `.gateway-launchd-unsupported`: macOS-only receipt that
    # launchd cannot supervise this host (exit 5/125, macOS 26+); written by the
    # detached fallback, cleared on successful bootstrap, read only by
    # `launchd_status()`'s accessor. Runtime state about the CURRENT boot, so
    # `state/`; a root copy reports `misplaced` until migrated.
    ".gateway-launchd-unsupported": "state/.gateway-launchd-unsupported",
    # `gateway_migration.json`: manifest of an UNFINISHED standalone->multiplex
    # migration, read on re-run to RESUME (losing it costs parked-profile
    # bookkeeping and a second fleet restart). Runtime state about an operation in
    # flight, hence `state/`; only accessor `gateway_migrate._manifest_path`.
    "gateway_migration.json": "state/gateway_migration.json",
    # The `name -> name` rows are the declared categories themselves (identity),
    # and the ONLY such rows: a declared category is exempt from `misplaced` by its
    # own name, so a rename INTO a category must keep a different destination
    # spelling to stay a relocation (see `pending_messages`).
    # `checkpoints` is NOT an identity row: it is no longer a category, and the
    # identity spelling would exempt the home-root copy from the `misplaced` check,
    # hiding an unmigrated store. Two segments (`backups/checkpoints`) make it a
    # RELOCATION: `category_relocations` reads merge mode off the name
    # (extensionless = `unit`), so the whole git store moves as one unit, destination
    # copy wins, interleaving by timestamp would leave an incomplete store.
    "checkpoints": "backups/checkpoints",
    "memories": "memories",
    # Bundled-skills opt-out marker, in the category it describes. Readers:
    # `sync_skills` seeding gate + `is_bundled_skills_opt_out`; writers: `profile
    # create --no-skills`, `hermes skills opt-out`. `get_hermes_home_path` honours a
    # ROOT copy, so an unmigrated home keeps its opt-out.
    ".no-bundled-skills": "skills/.no-bundled-skills",
    "skills": "skills",
    "plugins": "plugins",
    "cron": "cron",
    "hooks": "hooks",
    "logs": "logs",
    "sessions": "sessions",
    "backups": "backups",
    # RENAME, not identity: `state-snapshots` is no longer a category; its home is
    # `backups`, so a root copy stays reportable as `misplaced`. It points at the
    # category ROOT (not `backups/state-snapshots`): the source tree's entries are
    # the snapshots, landing at `backups/<snapshot-id>/` beside the archives.
    # Extensionless name = `unit` merge: destination copy authoritative, source
    # dropped whole (merging by timestamp would pair one snapshot's db with
    # another's manifest).
    "state-snapshots": "backups",
    "lsp": "lsp",
    "desktop": "desktop",
    # PER-PROFILE BY CONSTRUCTION -- this row says it does not move.
    # `get_task_script_path` anchors to the ACTIVE profile, `get_task_name` suffixes
    # per profile, and `hermes_service_roots` uses literal `<home>/gateway-service`
    # as the ownership classifier: a shared dir would let one profile's uninstall
    # delete another's launcher (the hazard `_targets_this_home` prevents).
    # Within it, `Hermes_Gateway[_sfx].cmd` bytes are read by NOTHING (launchers
    # derive `.vbs` from its PATH) -- recorded, not deleted: the Scheduled Task /
    # Startup entry point at that path. Never read `.cmd` bytes as source of truth.
    "gateway-service": "gateway-service",
    "skins": "skins",
    "pets": "pets",
    # The desktop/TUI profile-asset store (avatars); see the category row.
    "assets": "assets",
    "pastes": "pastes",
    "pending": "pending",
    # Three `name -> name` rows for declared categories that are NOT relocated:
    # every reader resolves a bare literal off the home, so a destination here would
    # claim code this table cannot see. `workspace`/`home` are `_PROFILE_DIRS`
    # extras (created with every profile): `workspace` holds user-authored trees
    # the plugin cannot re-create; `home` is the container-subprocess HOME bound by
    # path. Neither should grow a placement row.
    "workspace": "workspace",
    "home": "home",
    # `.curator_backups` is the ledger blob store, not the curator's snapshots -- see its category row.
    ".curator_backups": ".curator_backups",
    "scripts": "scripts",
    "platforms": "platforms",
    "cache": "cache",
    "state": "state",
    "runtime": "runtime",
    # Credential vault, declared in place -- see its category row.
    "vault": "vault",
}

DATA_ROOT_ENTRIES: dict[str, str] = {
    "kanban.db": "kanban/kanban.db",
    # NOT here: `desktop-build-stamp.json` / `web-ui-build-stamp.json` are INSTALL
    # payload (`layout_migration.MACHINE_PAYLOAD` carries them `<data>/cache/` ->
    # `<install>/cache/`; `gui_uninstall` reads the desktop one off the install
    # root). A build receipt overwrites itself and describes the install, never user
    # data -- re-homing `HERMES_HOME` must not move it. No DATA row: they belong to
    # the install-side `cache` category, and declaring them here put one name in two
    # tables answering for two roots (see `active_profile`).
    "shared-state.db": "shared/shared-state.db",
    # `spawn-ledger.json` is HERE because its readers are: Desktop attach-first
    # discovery (resolver normalises a profile home UP to the data root) and the
    # updater's orphan-proof (`ledger_entries`) -- neither enumerates profiles.
    # Each entry names its spawning profile, so one file holding many profiles loses
    # nothing. `state/`, not root: declared, so a root copy reports `misplaced` and
    # the data-root pass moves it. NOT pinned (unlike `.hermes-update-in-progress`):
    # every reader already resolves the DATA root, so this row is a declaration, not
    # a split. `_ledger_path` joins explicitly (no root-while-populated legacy
    # spelling); this row is the migration/validation surface.
    # Desktop reads it RAW off its resolved home (`spawnLedgerPath`, filename from
    # `backend-discovery.ts`); the updater proves a survivor from
    # `(pid, create_time)` via `ledger_entries` -> `_ledger_reapable_backend_pids`
    # and needs every install-wide backend in ONE answer. Per-profile copies would
    # need a reader enumerating `profiles/`; neither reader has one.
    "spawn-ledger.json": "state/spawn-ledger.json",
    # Update memo, HERE as one file per INSTALLATION, read/written by every profile
    # (reader `source_check.check_for_updates` via `get_data_root_path`; filename is
    # the install id). Keyed on (root, head, origin, branch, channel, ...) -- `home`
    # is NOT a key field: it changed no answer, it split one answer into N
    # byte-identical copies. `cache/` row: regenerable, 24h TTL; a root copy is
    # relocated by the ordinary data-root `cache` pass, not stranded.
    # Every other key field either names the checkout being compared or is
    # user-config a profile may set differently (`updates.channel` in its own
    # `config.yaml`; the Desktop branch setting) -- those keep separating profiles
    # that genuinely differ; only `home` split identical answers.
    "source-checks": "cache/source-checks",
    "bot_relay": "platforms/relay",
    # NOT here: `install_id` -- install root owns it IN PLACE
    # (`INSTALL_ROOT_ENTRIES["install_id"]`, lock ADJACENT there);
    # `layout_migration.MACHINE_PAYLOAD` carries it off the data root (`merge="date"`).
    # A `state/install_id` row here would name a position nothing occupies (split
    # install) or be dropped by the data pass (single-tree: `INSTALL_ROOT_OWNED_ENTRIES`
    # skips it, one name must not have two homes) leaving the file `misplaced`
    # forever. One row, on the owning side.
    # The TUI theme boot cache (`themeBoot.ts`) belongs in `state/`, not `cache/`:
    # it is a hint the next launch REPLAYS to avoid a wrong-theme flash ("a hint,
    # never an authority" -- a failed write costs one flash, not correctness).
    "tui-theme-boot.json": "state/tui-theme-boot.json",
    # Locks, not data: `.backup.lock` (cross-process backup slot) and `auth.lock`
    # (`with_suffix(".lock")` guarding one `auth.json` transaction) are CREATED by
    # their writers, advisory, byte meaningless once the holder is gone -- nothing
    # worth preserving, so either may move. They differ: `.backup.lock` is a LITERAL
    # guarding a whole-home operation -> `state/`. `auth.lock` is DERIVED from a
    # pinned base by one `with_suffix` serving every store scope, special-casing the
    # profile one would give one lock NAME three spellings. So `auth.lock` is
    # ADJACENT on both sides (`_DERIVED_ENTRIES`, category None), never relocated.
    ".backup.lock": "state/.backup.lock",
    # NOT here: `auth.lock` -- see the ADJACENT row in `_DERIVED_ENTRIES[DATA]`.

    # NOT here: `kanban.db.*.lock` -- filesystem-derived, declared ADJACENT in
    # `_DERIVED_ENTRIES[DATA]`. The data-root migration moves `kanban.db` and its
    # locks into `kanban/` together; they must never move apart.
    "profiles": "profiles",
    "kanban": "kanban",
    "shared": "shared",
    "platforms": "platforms",
    # `logs` (install-wide receipts) declared in place -- see its category row.
    "logs": "logs",
    # The one CHILD of that category the contract places by name, and it is a row rather than a
    # second-level grouping because every owner of it needs the whole path, not a grouping to
    # describe: ``hermes_cli.update_receipt``, ``pm.receipt`` and ``update_handoff`` write it,
    # ``hermes pm status`` reads it, and three desktop modules plus both desktop-update shims read
    # ``latest.json`` out of it. Until this row existed each of those spelled
    # ``<root>/logs/update_receipts`` by hand -- eleven sites in four languages, which is the
    # surface TD-5's step 6 exists to close.
    #
    # Declared RELOCATABLE although nothing has ever written a copy at the data ROOT: a
    # ``name -> name`` row would exempt the root spelling from the check, and the point of the row
    # is that a reader asks for the name instead of re-spelling the destination. A stale root copy
    # (if one ever appears) is then reported ``misplaced`` and carried by the ordinary data-root
    # ``logs`` pass instead of being stranded.
    #
    # The per-PROFILE spelling is a different name on a different side and stays readable only:
    # ``update_receipt._legacy_profile_receipt_dir`` is the ladder rung for an install that has
    # not migrated, and nothing writes there.
    "update_receipts": "logs/update_receipts",
    # The ``name -> name`` CATEGORY row, for the reason every other category row on this side is
    # one: ``desktop-plugins`` is a declared category, so it is exempt from the misplaced bucket by
    # its own name, and listing it means a reader sees it as declared rather than as an
    # ``undeclared`` regression. Every reader resolves it as a bare literal off the data root
    # (``DESKTOP_PLUGINS_DIR`` joined onto ``hermesHome`` in ``fs-ipc.ts``'s
    # ``desktopPluginsRoot()``, and the same constant joined by the install, remove and reconcile
    # paths), so a destination spelled here would be a claim about code this table cannot see --
    # what it buys is the declaration, not the placement.
    "desktop-plugins": "desktop-plugins",
    "cache": "cache",
    "state": "state",
    "runtimes": "runtimes",
    "models": "models",
}

# Every row here is `name -> name`: nothing on the install root relocates --
# owners spell bare literals off `get_install_root_dir()` and the installer
# rewrites the tree wholesale rather than migrating names. The rows are
# load-bearing: an unaccounted name reports as `undeclared`, and before this side
# the validator read the install root through the PROFILE/DATA tables (telling
# `install_id` it belonged at `state/install_id`).
# NOT `_IDENTITY_FILES` members: pinning is for a name nobody here can repoint,
# and every owner is in this tree (`install_identity` via
# `get_install_root_dir()`; the app-shaped names are placed by the INSTALLER,
# the same reason `INSTALL_ROOT_OWNED_ENTRIES` declines to relocate
# `install_id`). Declared in place is enough to keep the validator honest.
# `spawn-ledger.json` is NOT here: it is DATA-root state (`state/spawn-ledger.json`)
# and every reader already resolves the data root; a copy here is `undeclared`.
# Declared in place, the placement is recorded, which is enough to keep the
# validator honest without claiming a reader nobody consulted. Both roots have
# been corrected rather than one overruled: this table declares each name where
# it lives, and `DATA_ROOT_ENTRIES` no longer declares a `state/` home for
# `install_id`, so neither root is handed a verdict the other contradicts.
INSTALL_ROOT_ENTRIES: dict[str, str] = {
    # Per-physical-install identity (`hermes_cli.install_identity`), read by every
    # profile. Its lock is the ADJACENT row in `_DERIVED_ENTRIES[INSTALL]`.
    "install_id": "install_id",
    # The installer that REBUILDS this tree -- beside the tree it owns, not in a category.
    "hermes-setup.exe": "hermes-setup.exe",
    # Desktop's Electron main process, part of the application the installer laid
    # down, not runtime state accumulated in the install root.
    "electron-main.mjs": "electron-main.mjs",
    # Installer cache of downloaded install scripts (`install-<ref>.ps1/.sh`),
    # refreshed by `_refresh_bootstrap_cache_scripts`: machine payload keyed to the
    # checkout it was fetched for. Sits at the install ROOT because the non-Python
    # owners (`paths.rs::bootstrap_cache_dir`, `bootstrap-runner.ts::bootstrapCacheDir`)
    # join the bare name onto the install root and the installer expects it there.
    # All three owners must resolve `<install root>/bootstrap-cache`.
    "bootstrap-cache": "bootstrap-cache",
    # Category identity rows (declared categories are exempt from `misplaced` by
    # name), in `INSTALL_CATEGORIES` order.
    "hermes-agent": "hermes-agent",
    ".agents": ".agents",
    "bin": "bin",
    "tools": "tools",
    "installs": "installs",
    "cache": "cache",
    "logs": "logs",
}

_ROOT_ENTRIES: dict[str, dict[str, str]] = {
    PROFILE: PROFILE_ROOT_ENTRIES,
    DATA: DATA_ROOT_ENTRIES,
    INSTALL: INSTALL_ROOT_ENTRIES,
}

# Names that MUST stay at the home root, never moved. Identity detection
# (`_HERMES_HOME_MARKERS`/`_PROFILE_IDENTITY_MARKERS`) is reason 1, not the only
# one. A name earns a place here only if the reader that would break is NOT one
# this commit can repoint in the same breath as the row:
# 1. IDENTITY DETECTION decides a home/profile is real. Moving one silently
#    makes the home look like an arbitrary directory; the profile stops being
#    listed, served and resolvable with `-p`.
# 2. OWNER OUTSIDE PYTHON reads it at the root (relocating splits one protocol
#    across two spellings; un-repointed owners keep reading the old path silently).
#    `active_profile` on the data side is the same shape.
# 3. CROSS-PROCESS HANDSHAKE inside a TTL window between two live processes.
#    Both sides cannot be repointed in one commit when one side is already
#    running (see the planned-stop markers below).
# 4. LOCATION IS PART OF WHAT IT IS (path-length budget, bound peer address).
# A name whose every reader is in this tree does not belong here however
# short-lived -- see `.gateway-launchd-unsupported`, which relocates.
PROFILE_IDENTITY_FILES: tuple[str, ...] = (
    "config.yaml", "SOUL.md",
    "profile.yaml",
    # NOT here any more: `.no-bundled-skills`, `state.db`, `.env`, `auth.json` --
    # all readers are in this tree and now have new->legacy ladders
    # (`get_hermes_home_path` honours a ROOT copy for the marker;
    # `_STATE_DB_CANDIDATES`/`_ENV_FILE_CANDIDATES`/`_AUTH_STORE_CANDIDATES`
    # for the rest); the `PROFILE_ROOT_ENTRIES` rows are the declaration now.
    # Each of the three files keeps its candidate list as the ladder that reads it
    # at both spellings (`_STATE_DB_CANDIDATES`, `_ENV_FILE_CANDIDATES`,
    # `_AUTH_STORE_CANDIDATES` -- also named in the trailing comments below).
    # NOT here: `HERMES.md`/`IDENTITY.md`. `_PROFILE_IDENTITY_MARKERS` is
    # (`config.yaml`, `SOUL.md`, `profile.yaml`) -- neither name is in it, so pinning
    # them asserts a reader that does not exist. `IDENTITY.md` is an OpenClaw import
    # artefact merged into `SOUL.md`; `HERMES.md` is a project-context file found by
    # walking UP from the CWD to the git root (`_load_hermes_md`), anchored to a
    # project, not a home. `website/docs/guides/migrate-from-openclaw.md` lists
    # `IDENTITY.md` as "Merge into SOUL.md", and `HERMES.md` is found like
    # `AGENTS.md`/`CLAUDE.md` -- a repo-scoped search with a repo-scoped answer.
    # Do not re-add them; a future case argues via the reader
    # and `_PROFILE_IDENTITY_MARKERS`.
    # NOT here any more: `.hermes-update-in-progress` (+`.mutex`) -- pinned on the
    # DATA side now (`DATA_ROOT_IDENTITY_FILES`): every non-Python owner resolves
    # the data root, so pinning them to a PROFILE root split "the" lock across roots.
    # Still pinned there (nine external owners read a bare literal).

    # Gateway POSIX socket + fallback pointer. PINNED: location is a function of
    # path LENGTH. `resolve_server_socket_path` keeps `<home>/gateway.sock` only
    # while the full path fits `_MAX_UNIX_PATH` (100, under the 104/108 `sun_path`
    # cap); deeper homes get a temp-dir socket plus `gateway.sock.path` at the home.
    # Inserting `state/` (+6 bytes) pushes MORE homes over the boundary into the
    # two-hop fallback. And the socket is a live bind address: peers resolved the
    # exact pathname, so renaming hands clients an address nothing listens on
    # (degraded liveness heuristic, not an outage -- not worth the regression).
    # `gateway.sock.path` pinned with it: the ONLY durable record of the fallback
    # location, written by the server, read by every client, existing exactly when
    # `gateway.sock` does not. Move one without the other and the pointer is orphaned.
    # Neither `resolve_server_socket_path` nor `resolve_client_socket_path` is
    # repointed: the decision is that NOTHING here moves. The client treats a
    # connectable socket as liveness and falls back to a PID scan, so a wrong
    # move degrades that heuristic instead of failing loudly.
    "gateway.sock", "gateway.sock.path",

    # Two 60s handshake markers distinguishing a deliberate `gateway stop`/`--replace`
    # (exit 0) from an unexpected SIGTERM (exit non-zero, service manager revives):
    # the STOPPER writes, the TARGET consumes (content: target pid + start time,
    # a PID-reuse guard). ROOT-PINNED: writer and reader are two live processes and
    # only one is this commit -- the target may already be running while the home is
    # upgraded, so there is no "repoint both". If the consuming target cannot see
    # the marker it reads a deliberate stop as a crash (exit 1) and the supervisor
    # revives a stopped gateway. The 60s TTL bounds staleness; it does nothing for a
    # marker the target cannot see -- short TTL must not be judged "disposable".
    # `gateway/run.py` consumes the marker ONCE; a miss makes the deliberate stop
    # read as a crash (exit 1), so `Restart=on-failure` / `KeepAlive` revive a
    # gateway whose sockets are already closed. `hermes gateway stop` writes the
    # marker then WAITS for the target to exit -- the reader is a running binary,
    # not a row this commit can repoint.
    # `.gateway-takeover.json`: same handshake, replacer vouches for target identity.
    # Both are also read as bare literals from a signal handler that must not import
    # heavy modules (`shutdown_forensics._shutdown_context`).
    ".gateway-planned-stop.json", ".gateway-takeover.json",
)

# Data-root pinned names: first entries by reason 1 (identity detection /
# sticky `active_profile`); the update marker + mutex by reason 2 (external
# owners read them at the root). No reason-3/4 members; a data root is often the
# operator's own VCS repo, so a stronger argument is needed here.
# Reason 3/4 candidates here would need that stronger argument: the data root
# is routinely the operator's own version-control repository, so pinning extra
# names there has a wider blast radius than on a profile home.
DATA_ROOT_IDENTITY_FILES: tuple[str, ...] = (
    # `MIGRATED_TO_PROFILES_DEFAULT.md`: pointer written by the default-profile
    # move; nothing here creates/reads it yet -- declared so a home carrying it is
    # recognised, not a regression. `active_profile`: sticky profile pointer read at
    # the ROOT -- must NOT also appear in `DATA_ROOT_ENTRIES` under `state/` (two
    # spellings cannot both be true; the root one is on disk).
    "MIGRATED_TO_PROFILES_DEFAULT.md", "active_profile",
    # `auth.json`: machine-wide credential store (`<data root>/auth.json` in profile
    # mode). Held at the root HERE, not by `shared` (whose rows are relocations) --
    # and it anchors the ADJACENT `auth.lock` derived row below.
    "auth.json",
    # Update concurrency guard + desktop sidecar mutex, PINNED at the DATA root:
    # every owner resolves the data root -- Tauri updater returns `$HERMES_HOME`
    # verbatim (`paths.rs`), both desktop-update shims read `$HERMES_HOME`, Electron
    # normalises a `profiles/<name>` home UP to its root (`resolveDesktopHermesHome`),
    # and the two Python sites resolve `get_default_hermes_root()`.
    # Concretely: Tauri `update_in_progress_marker` (twelve call sites in
    # `update.rs`) lands there; the POSIX/Windows desktop-update shims read
    # `$HERMES_HOME` and nothing else; Electron's `update-marker.ts`, `main.ts`,
    # `remote-lifecycle.ts`, `managed-ssh-update.ts` and
    # `windows-remote-lifecycle.ts` all resolve the data root; and the Python
    # `update_lock` / `update_stage` sites resolve `get_default_hermes_root()`. Still PINNED, not
    # relocated under `state/`: a relocation row cannot repoint nine owners in Rust,
    # TypeScript, PowerShell and bash, and a second file holding "the" update lock is
    # the failure this pin prevents. Do not re-propose the move from Python alone.
    ".hermes-update-in-progress", ".hermes-update-in-progress.mutex",
)

_IDENTITY_FILES: dict[str, tuple[str, ...]] = {
    PROFILE: PROFILE_IDENTITY_FILES,
    DATA: DATA_ROOT_IDENTITY_FILES,
    # Install root pins nothing: no name here meets the pin test (identity reader,
    # external owner, live handshake, or location-as-meaning that this commit cannot
    # repoint). The installer-placed app names (`hermes-setup.exe`, `electron-main.mjs`,
    # `bootstrap-cache`) are declared in place in `INSTALL_ROOT_ENTRIES` instead --
    # pinning would assert a decision about readers no Python table consulted. Enough
    # to stop the validator inventing a `cache/` destination for them.
    INSTALL: (),
}

# Names Hermes WRITES at the root for a person/machine editor to read; no code
# reads them back. A third bucket:
# - not `DATA_ROOT_IDENTITY_FILES`: every member there is read by code; this
#   receipt is written by `layout_migration` and read by nobody -- putting it in
#   the identity table would assert a nonexistent reader.
# - not `UNMANAGED_ENTRIES`: members there are neither created nor classified by
#   Hermes; this one IS Hermes's own (written on a run that moved something).
# Declaring it stops the validator calling the migration's own receipt a
# regression -- the one regression this layout must not produce.
DATA_ROOT_MARKERS: tuple[str, ...] = (
    # Layout-migration record, written by `write_layout_receipt` only when a run
    # moved something, rewritten by later converging runs. NOT a convergence marker:
    # nothing branches on it; deleting it costs only the history.
    "MIGRATED_TO_LAYOUT_CONTRACT.md",
)

_MARKERS: dict[str, tuple[str, ...]] = {
    PROFILE: (),
    DATA: DATA_ROOT_MARKERS,
    # No marker here: `.machine-root-migrated.json` is machine bookkeeping the
    # operator never opens (rewritten each converging run) -- `UNMANAGED_ENTRIES`
    # below, not a person-readable marker.
    INSTALL: (),
}


# Categories a profile MAY hold as a LINK to one shared tree
# (`<data root>/shared/<category>`, a Windows junction per profile) instead of
# its own. DECLARED, NOT MANAGED: nothing here creates, repairs or resolves a
# link, and no consumer may start doing so from this table.
# Reason: these hold only downloaded assets, no per-profile config -- five
# profiles downloading identical language servers/spritesheets is five redundant
# copies. It is a statement about where the BYTES are: `<home>/pets/<slug>/`
# reads the same either way; the category stays a category.
# Recording the convention is what lets validator, migration and removal guard
# behave correctly around a link -- and the contract stops there. It does not
# create, repair or resolve links on the operator's behalf.
# Declared rather than created because writing a link into someone's home
# unasked silently changes what profile-delete, data-wipe and uninstall touch --
# that needs the operator's decision, not this table's silence. A named category
# is not required to be a link. Do not add a writer.
SHARED_CATEGORY_LINKS: dict[str, str] = {
    # npm staging tree (`node_modules` + `bin/`), identical for every profile.
    "lsp": "shared/lsp",
    # The mascot store: one directory per slug, all of them the same downloads for everyone.
    "pets": "shared/pets",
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

    ``dot_prefixed`` covers the third way, and it is the only row on any side that
    needs it: a guard written as a DOT-PREFIXED sibling of a base that has no
    extension to replace, so ``install_id`` yields ``.install_id.lock``
    (``hermes_cli.install_identity._install_id_file_lock``, one hard-coded
    ``root / ".install_id.lock"`` literal). The match is a leading dot, then the
    anchor, then the prefix and suffix as usual, and ``base`` is still reported
    whole — which is the part that matters here: with the dot spelled as part of the
    base, ``.install_id`` would be the reported owner and every reader would be told
    the lock belongs beside a temporary file prefix rather than beside the identity
    it guards. It is a flag rather than a second mechanism because it changes only
    the head of the same comparison and no existing row is ``True`` for it.
    """

    base: str
    prefix: str
    suffix: str
    category: str | None
    replaces_suffix: bool = False
    dot_prefixed: bool = False


# Real homes hold filesystem-DERIVED names (SQLite `-wal`, maintenance
# `.<kind>.lock`, updater `.bak` beside the copied file) that a literal table
# cannot list; without this table the validator reports them on healthy homes.
# A literal entry table cannot enumerate names the filesystem derives from a
# declared entry, so this table declares the DERIVATION instead of the names.
# A healthy home carrying them is conforming, not a cluster of violations.
# Reach limit: every row is matched against the home ROOT listing only
# (`check_home` does one `iterdir()`, which also keeps it out of the `lsp`/`pets`
# junctions), so derived names INSIDE a category (e.g.
# `state/gateway.loop-tick.<pid>.sock`) need no row -- already inside a declared
# category, and a sub-path rule no allowed `iterdir()` could check would be an
# unchecked second declaration. No mechanism is invented for it.
# Order is contract: scanned in order, first match wins -- ADJACENT sidecar rows
# come before `.lock`/`.bak` rows for the same base.
_DERIVED_ENTRIES: dict[str, tuple[DerivedEntry, ...]] = {
    PROFILE: (
        # ADJACENT. SQLite resolves `-wal`/`-shm`/`-journal` against the exact database
        # path, so they stay beside `state.db` wherever it resolves (migration
        # `adjacent_companions`). Suffixes spelled as SQLite appends them.
        DerivedEntry("state.db", "", "-wal", None),
        DerivedEntry("state.db", "", "-shm", None),
        DerivedEntry("state.db", "", "-journal", None),
        # ADJACENT -- the only non-SQLite row here. `auth.lock` is
        # `auth_path.with_suffix(".lock")`: a function of its base, staying beside
        # wherever the base resolves (`auth.json` now relocates to `state/`). One
        # derivation site serves profile, global-root and every write-through store, so
        # "relocate it, but only for the profile" would give one lock NAME three
        # spellings. Lock content is meaningless once the holder is gone; adjacency is
        # all its location buys. `replaces_suffix` because `with_suffix` swaps the
        # extension (stem + suffix; a hypothetical `author.lock` also matches -- loose,
        # but erring ADJACENT is the safe direction: "stays", never "moved").
        DerivedEntry("auth.json", "", ".lock", None, replaces_suffix=True),
        # RELOCATABLE. Admission locks (`fts_rebuild_admission`, `_open_lock_file`,
        # created `a+b`) guard work, not data, and do not resolve against the database
        # path -- unlike the sidecars above they may live under `state/`.
        DerivedEntry("state.db", "", ".lock", "state"),
        DerivedEntry("state.db", "", ".bak", "backups"),
        # RELOCATABLE. `config.yaml` is PINNED but its backups need not stay beside it:
        # the writer `_backup_existing` COPIES (`shutil.copy2`, never half-written), the
        # rollback `_restore_backups` walks the returned `{original: backup}` mapping
        # (not a re-derived name), and `atomic_config_write` stages inside config's own
        # directory -- so atomicity is a property of THAT directory, unaffected.
        # `config_backups` already moved its copies to `backups/` (excluded from full
        # backups, so copies never nest). Unmatched names keep the beside-original form.
        DerivedEntry("config.yaml", ".bak-", "", "backups"),
    ),
    # No ADJACENT SQLite rows here: both data DBs (`kanban.db`, `shared-state.db`)
    # are RELOCATABLE root entries, so `-wal`/`-shm` follow the database in the same
    # move. The path-derived kanban locks ARE adjacent: both are computed from the
    # DB path at the call site (`with_name(name + ".init.lock"/".dispatch.lock")`)
    # and `kanban_db_path` is per-board (env override, `default`, or `board_dir(slug)`)
    # -- a root can hold several DBs, each lock named after its own. Moving
    # `kanban.db` without its locks would leave advisory guards flocking files beside
    # a database nobody opens: holders conclude exclusive access while guarding
    # nothing.
    DATA: (
        # One row for both kinds: the middle segment is the lock's own discriminator,
        # so a third `.<kind>.lock` needs no row.
        DerivedEntry("kanban.db", "", ".lock", None),
        # ADJACENT, as on the profile side: `_auth_store_lock`'s `with_suffix(".lock")`
        # on the data-root `auth.json` writes this lock HERE. (Previously declared
        # RELOCATABLE into `state/` with no reader repointed.)
        DerivedEntry("auth.json", "", ".lock", None, replaces_suffix=True),
    ),
    # ADJACENT: the install-id guard is worthless anywhere but beside what it
    # guards. `_install_id_file_lock` holds `flock`/`msvcrt.locking` on
    # `root / ".install_id.lock"` across the read-then-mint window -- the window in
    # which two starters would each mint a different identity. Advisory: a holder
    # that cannot find it concludes it has exclusive access and proceeds.
    # Also ADJACENT (not RELOCATABLE) because the BASE never moves: `install_id` is
    # declared in place, with no `state/` to relocate to. `dot_prefixed` because the
    # writer spells a literal `.install_id.lock` -- see `DerivedEntry`.
    INSTALL: (
        DerivedEntry("install_id", "", ".lock", None, dot_prefixed=True),
    ),
}

# Names that may sit at a root without being Hermes's to classify: the data
# root is often the operator's own VCS repo (`.git` is not a violation), and
# `.machine-root-migrated.json` is ours but operator-owned neighbourhood.
UNMANAGED_ENTRIES: dict[str, tuple[str, ...]] = {
    # `.migrated-from-root.json` (root->profiles marker) is here, not in
    # `PROFILE_ROOT_ENTRIES`: Hermes's own artefact the layout deliberately does not
    # manage. Its reader must not fail (`KeyError`) because a table row changed, so
    # it lives in the informational bucket -- skipped, never a failure. ROOT spelling
    # is what `scripts/migrate_default_profile.py` writes and its reader honours; a
    # `state/` copy from an earlier relocation row is not what the contract
    # guarantees. Nothing on this branch creates or reads it yet; the row keeps a
    # home carrying it recognised.
    PROFILE: (".git", ".gitignore", ".gitattributes", ".migrated-from-root.json"),
    DATA: (".git", ".gitignore", ".gitattributes", ".machine-root-migrated.json"),
    # No git names: the repo is one level DOWN (`hermes-agent/.git`), never an
    # install-root name. `.machine-root-migrated.json` is on all three sides for one
    # reason: it is this series' convergence marker, unmanaged wherever it appears.
    # `.pytest_cache` is a test tool's dir (not product output; developer checkouts
    # live at `<install root>/hermes-agent`, so other roots never carry it) --
    # declared by NAME rather than special-cased in the validator, per this table's
    # discipline: exempted by being named, not by a matching rule.
    # `AGENTS.md` is the operator's hand-maintained project-memory file: Hermes
    # neither creates nor manages it, so the validator must not report it -- NAMED,
    # not merely tolerated.
    INSTALL: (".machine-root-migrated.json", ".pytest_cache", "AGENTS.md"),
}

@dataclass(frozen=True)
class RetiredPath:
    """A ``<category>/<name>`` path the operator has RETIRED: its presence is expected, not a failure.

    The shape this exists for is TD-23's second pair: a relocation whose destination was moved
    again leaves the PREVIOUS destination populated and addressless. Nothing points at it, no
    resolver returns it, and no table row covers it -- so the validator's only honest verdict would
    be "a stray path", which is exactly wrong for a directory the operator has decided to keep.
    Naming it here moves the report line from ``shadow`` to ``retired``.

    It is NOT a ratchet and NOT a baseline. There is no counter, no per-file tuple, and no
    "only shrinks" mechanic: a path retired here that disappears and comes back is still reported
    as retired, because the point is the REPORT, not preventing the reappearance. Deleting the
    directory is the operator's call, and so is adding a row; the layout engine never merges,
    moves or removes a retired path.

    ``since`` is an ISO date, not a timestamp: the question a later reader asks is "was this
    already retired when I hit it", and a day is the precision that answers it.
    """

    path: str
    reason: str
    since: str


#: Retired paths per side, spelled relative to that side's root (``state/runtime``).
#: EMPTY ON PURPOSE at the time this table landed (TD-23): the three pairs it was measured
#: against -- ``telemetry``/``state/telemetry``, ``runtime``/``state/runtime`` and
#: ``platforms/relay``/``state/bot_relay`` -- are all still unreconciled, and what happens to
#: each is an operator decision with data in it, not a validator's. A row is added when the
#: operator decides to keep the path where it is; until then the check keeps reporting it.
RETIRED_LAYOUT_PATHS: dict[str, tuple[RetiredPath, ...]] = {
    PROFILE: (),
    DATA: (),
    INSTALL: (),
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

# Top-level dirs a fresh home is created with, in creation order. Declared
# categories are NOT all scaffolded: materialising a path nothing writes teaches
# users to look in an empty place. Every declared category lands in exactly one
# of this table or `_LAZY_CATEGORIES`. Category HEADS only (`logs/curator` is a
# subdir of `logs`; `hermes_cli.config` names it where the need arises).
# None can fall through and be created by nothing -- the partition is total
# for bootstrapped homes (profile and data sides).
_SKELETON_DIRS: dict[str, tuple[str, ...]] = {
    PROFILE: (
        "sessions", "logs", "memories", "skills", "plugins", "cron", "hooks",
        # `skins` scaffolded with the user-authored run (hooks, plugins, memories,
        # skills): a hand-written skin needs its dir to exist. `backups` is NOT
        # scaffolded though equally user-facing -- it is a destination Hermes COPIES to,
        # so the first backup is its first content.
        "skins",
        # `pets` scaffolded like `skins`: `installed_pets` admits any `pets/` dir with
        # a usable spritesheet (no manifest, no Hermes write), so hand-authored mascots
        # behave like installed ones. Same reader contract, scaffolded beside `skins`
        # rather than left to lazy `mkdir`.
        "pets",
    ),
    # Six of eight data categories; `runtimes`/`models` are lazy below.
    DATA: ("profiles", "kanban", "shared", "state", "cache", "platforms"),
    # Install root is in NEITHER partition: nothing bootstraps it from this module
    # (`ensure_hermes_home`/`create_profile` scaffold profiles; data categories are
    # created by their first writer). The installer lays the whole tree down in one
    # pass on install, not on config load. An empty row is the truthful answer --
    # scaffolding here would create dirs made by nothing, whose first write either
    # fails or silently invents a path the contract never promised.
    # The partition rule ("every declared category lands in exactly one table") is
    # a claim about a home something bootstraps; the install root is outside it,
    # which is why this empty row does not break that rule. Hence
    # `lazy_categories` is empty too: every category's first writer is KNOWN (the
    # installer / an `installs/` payload), and none is a caller of this module. The
    # contract's "Fresh home" column for this side comes from the installer.
    INSTALL: (),
}

# The other half of the partition: categories created on first write, never
# scaffolded. Declared as a table (not derived) so validator/tests can check it
# against the category table; each reason is recorded next to its decision, and
# is its first writer.
_LAZY_CATEGORIES: dict[str, dict[str, str]] = {
    PROFILE: {
        "state": "gateway status, queues, heartbeats -- the first run writes them",
        "runtime": "pid/lock/sandbox files appear on the first spawn, never before",
        "cache": "model catalogs and tool spill: written on first use, safe to wipe",
        "pending-messages": "outbound messages buffered by a shutdown that has not happened",
        "pastes": "a debug paste exists only once something has pasted",
        # The desktop's own staging dir: ``writeComposerPaste`` mkdirs it on the first large paste
        # and nothing else creates it, so a CLI-only home never has it.
        "composer-pastes": "the desktop app's first large-text paste (composer-paste.ts mkdirs it)",
        # Not "submitters awaiting approval" -- there are no submitters in this tree. It is
        # written by ``tools/write_approval.stage_write`` the first time a gated subsystem
        # (memory or skills) proposes a write for review, and nothing else creates it.
        "pending": "a staged memory or skills write exists only once one has been proposed",
        "backups": "the first backup, pre-update archive, quick snapshot or /rollback turn writes it",
        "desktop": "the desktop app creates its own on launch, not the CLI",
        "gateway-service": "generated when a service is installed, not before",
        "lsp": "the first language-server install writes it",
        "platforms": "the first platform adapter writes its pairing/session state",
        "scripts": "user-authored alongside cron jobs; created by the user, not scaffolded",
        # In-place categories are LAZY: their first writer is outside the layout (a
        # plugin joining the profile, a container subprocess, a curator ledger append).
        # `_PROFILE_DIRS` scaffolds all three at profile CREATE -- both true: an empty
        # dir handed to a plugin is not a category the layout promises to pre-create.
        "workspace": "the google_meet plugin's first node registry or meeting write",
        "home": "the first container-backed tool subprocess that needs a HOME to persist under",
        ".curator_backups": "the first skill-ledger append that stores a blob",
        "vault": "the first credential saved (hermes vault add, the Desktop dialog, or a vault-save prompt)",
        "assets": "the first profile avatar set through the desktop/TUI",
    },
    DATA: {
        "runtimes": "a runtime is downloaded by an install the user asked for",
        "models": "model weights are downloaded by an install the user asked for",
        # `backups` is a destination Hermes COPIES to (`create_quick_snapshot` and the
        # full-archive writer `mkdir` it on first use); scaffolding an empty recovery
        # dir in every fresh data root teaches operators to look where nothing is.
        "backups": "the first full archive or quick snapshot writes it",
        # Created by the desktop app itself: `desktopPluginsRoot()` `ensureDir`s on
        # every launch/IPC, before any plugin exists. Lazy like profile `desktop`: a
        # CLI-only install never launches the app, so scaffolding an empty plugin root
        # everywhere creates a dir the app makes for itself anyway.
        "desktop-plugins": "the desktop app resolving its app-level plugin root on launch (fs-ipc.ts desktopPluginsRoot)",
        # Nothing scaffolds it; a root that never ran an update/pm sync has no `logs/`.
        "logs": "the first update or pm receipt an updater run writes",
    },
    # Empty: install root is outside the scaffolded/lazy partition (see
    # `_SKELETON_DIRS`); its first writer is the installer, not a caller here.
    INSTALL: {},
}


def _require_side(side: str) -> None:
    if side not in _SIDES:
        raise ValueError(f"Unknown Hermes home side {side!r}; expected one of {', '.join(_SIDES)}.")


def sides() -> tuple[str, ...]:
    """Every declared side, in declaration order.

    Public because "how many sides are there" is a question with one answer, and the three
    places that used to answer it by writing down ``(PROFILE, DATA)`` each held a copy that
    nothing would have updated when a fourth root arrived. A validator that accepted two sides
    would reject the third with a ``ValueError`` about the wrong roots; the whole point of the
    install side is that the other tables already had to learn about it.
    """
    return _SIDES


def categories(side: str) -> tuple[Category, ...]:
    """The declared :class:`Category` rows of *side*, in declaration order.

    The rows rather than their names, because every consumer that walks them wants the purpose
    and the ``disposable`` flag too — and a caller that reached for ``PROFILE_CATEGORIES if side
    == PROFILE else DATA_ROOT_CATEGORIES`` silently answered ``DATA``'s table for any side it
    had not heard of, which is the exact failure a third side turns from latent into loud.
    """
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
    the name shares no head with the base at all; a ``dot_prefixed`` row matches a
    leading dot, then that anchor, then the prefix and suffix as usual.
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

    Unmanaged names, derived names and DECLARED MARKERS are accounted for, so they
    are skipped: a caller here wants real violations, not the operator's ``.git``,
    not ``state.db-wal``, and not a receipt this module's own migration writes. A
    marker joins the skip list rather than the ``declared`` set it is compared
    against only because the set is the one ``classify`` resolves against, and a
    marker has no placement and no identity -- it is DECLARED-BUT-INERT, which is
    a third disposition neither :data:`DATA_ROOT_IDENTITY_FILES` nor
    :data:`UNMANAGED_ENTRIES` covers.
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
