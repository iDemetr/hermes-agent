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
    # NOT disposable, and the correction is about what the contract itself put here. Four real
    # SQLite databases are relocated into this category by the rows below -- ``projects.db``,
    # ``verification_evidence.db``, ``memory_store.db`` and ``response_store.db`` -- and they are
    # the only copies: nothing mirrors them and no backup routine claims them, because
    # ``hermes_cli.backup`` snapshots a ``*.db`` through ``sqlite3.backup()`` rather than
    # archiving the file. "Runtime state safe to lose between runs" described the pid/lock rows
    # and the queues, and the category is genuinely MIXED: those are disposable, the databases
    # are not. A two-valued flag cannot say that, and it said the wrong half.
    #
    # The flag is also cheap to be wrong about. It has exactly two readers in the whole tree --
    # the contract generator's "Disposable" column and one assertion about ``pets`` -- so the
    # cost of the wrong value is a published page telling an operator a category is safe to
    # delete when four of its files are the user's only copy of their projects, verification
    # evidence, memories and stored responses. Flipping it is one line; being wrong is not
    # recoverable, because a deleted ``memory_store.db`` does not come back from anywhere.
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
    # ``hermes_home_layout.Subcategory`` carries the declaration for ``backups/checkpoints`` so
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
    # ``assets`` is the desktop/TUI's profile-asset store, and it was live before this row
    # existed: ``tui_gateway.methods_profiles``'s ``profiles.set_asset`` writes
    # ``<home>/assets/avatar.<ext>`` (png/jpg/webp, one canonical file per asset, atomic
    # replace via a .tmp sibling) and ``profiles.get_asset`` / the roster's ``has_avatar``
    # read it back. Declared IN PLACE: the writer spells the path as a literal off the
    # profile dir, so a placement row would be a claim about code this table cannot see.
    # NOT disposable -- the file is the only copy of an avatar the user uploaded.
    Category(
        "assets",
        "Profile display assets managed through the desktop/TUI: avatar images as "
        "assets/avatar.<png|jpg|webp>, written atomically by the profiles.set_asset RPC.",
        False,
    ),
    Category("pastes", "Debug pastes and pending pastes.", True),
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
    # The three below were live entries on real profile roots for longer than the contract had a
    # row for them, and all three are DECLARED IN PLACE -- none of them has a relocation row, and
    # that is the decision rather than the absence of one. Each is a name the code resolves as a
    # bare ``<home>/<name>`` literal from an owner OUTSIDE the layout's own vocabulary (a plugin,
    # a subprocess environment, a curator ledger), so a placement row would need every one of
    # those owners repointed before it could be honest -- and each has a reason not to be.
    #
    # ``workspace`` is the google_meet plugin's project tree:
    # ``plugins/google_meet/node/registry.py``, ``node/server.py``, ``cli.py`` and
    # ``process_manager.py`` all build ``<home>/workspace/meetings/`` themselves. It is also
    # already a documented extra of ``hermes_cli.profiles._PROFILE_DIRS`` -- the contract simply
    # never learned about it -- so this row records a fact rather than inventing one. It is NOT
    # relocated: the directory holds USER-AUTHORED trees (on a real profile: two hand-written
    # analysis scripts sitting loose at the root, not under ``meetings/``), so a relocation would
    # move data the plugin did not write and cannot re-create.
    Category(
        "workspace",
        "The user project tree plugins keep state under, currently "
        "workspace/meetings/ for the google_meet plugin. User-authored; never relocated.",
        False,
    ),
    # ``home`` is the back-compat HOME for tool subprocesses: host subprocesses keep the real
    # HOME so CLI credentials stay visible, while containers get ``{HERMES_HOME}/home`` so their
    # persisted state lands in the profile. ``hermes_constants.get_subprocess_home`` is the one
    # resolver. Also an extra of ``_PROFILE_DIRS``, and also empty on every real profile here --
    # declared because the resolver exists and the name is Hermes's, not because anything was
    # found in it.
    Category(
        "home",
        "Back-compat HOME for tool subprocesses (containers persist state here): "
        "hermes_constants.get_subprocess_home().",
        False,
    ),
    # ``vault`` is the encrypted credential store behind browser autofill
    # (``agent/vault_store.py``: ``vault.json.enc``, the Fernet ``vault.key`` and the
    # ``.vault.lock`` serialising a read-modify-write cycle). Declared IN PLACE for the same
    # reason as ``workspace``, ``home`` and ``.curator_backups``: every owner resolves
    # ``<home>/vault`` as a literal (``VaultStore.__init__``), so a placement row would be a
    # claim about code this table cannot see. NOT disposable, and the flag is load-bearing
    # here: the store is the only copy of credentials the model never sees, nothing
    # regenerates a deleted item, and the encrypted payload is unrecoverable without its key.
    Category(
        "vault",
        "Encrypted, profile-scoped credential vault for browser autofill: vault.json.enc "
        "(Fernet-encrypted items), vault.key, and the .vault.lock guard.",
        False,
    ),
    # ``.curator_backups`` is NOT the curator's snapshot directory and the shared name is a
    # genuine trap. ``agent/curator_backup.py::_backups_dir`` writes its tar snapshots to
    # ``skills/.curator_backups/<utc-iso>/skills.tar.gz``; the ROOT ``.curator_backups/`` holds
    # ``blobs/``, the content-addressed store behind the SKILL LEDGER
    # (``tools/skill_ledger.blobs_dir`` -> ``get_hermes_home() / ".curator_backups" / "blobs"``).
    # Two owners, two homes, one name. Declared in place because both owners spell their path as
    # a literal off the home: the ledger's blob store is what ``hermes curator diff`` and the
    # rollback path read back, and moving it under ``skills/.curator_backups/`` would bury a
    # live store inside the directory the snapshot pruner walks.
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
    # NOT disposable, and this is the sharpest version of the argument the profile-side
    # ``lsp`` row makes in the other direction. ``lsp`` IS disposable precisely because a NAMED
    # COMMAND rebuilds it (``agent.lsp.install.try_install`` -> ``_install_npm``), so a delete
    # costs a 36 MB re-install and nothing else. Nothing here rebuilds this: a desktop plugin is
    # third-party code the user installed through the app, and the one writer that would recreate
    # the directory after a wipe -- ``apps/desktop/electron/fs-ipc.ts``'s
    # ``desktopPluginsRoot()`` calling ``ensureDir`` -- recreates the EMPTY ROOT and nothing
    # inside it. So a delete does not degrade, it ERODES: the app comes back up showing an empty
    # plugin list, which is indistinguishable from never having installed anything, and the
    # reinstall path is a human remembering a name and finding its source again.
    #
    # "Everything in it is re-fetched by the installer" is the sentence ``runtimes`` and
    # ``models`` get to say and this cannot, because the installer has never heard of a desktop
    # plugin. The profile side's ``plugins`` row is ``False`` for the same content reason.
    #
    # It is declared at the DATA root rather than under a profile, and that placement is the
    # point rather than an accident of where the code happened to put it. ``fs-ipc.ts:116-120``
    # states the rule outright: a desktop plugin extends THIS APP, not an agent, so it must stay
    # installed and loaded whichever profile / gateway / machine the window is pointed at. And
    # profile-scoped copies are the LEGACY spelling being migrated away from, not an alternative
    # that was never ruled out -- ``desktop-plugins-root.ts``'s
    # ``migrateProfileScopedDesktopPlugins`` renames every ``profiles/<name>/desktop-plugins/<x>``
    # up here and deletes the emptied profile roots. So the root spelling is where the migration
    # is going, which is the same argument the profile-side ``pending_messages`` row makes about
    # why a rename is reportable and an identity row is not.
    Category(
        "desktop-plugins",
        "App-level desktop plugin root: one directory per installed desktop plugin, each with its "
        "materialized desktop half and .hermes-package.json. App-wide by construction — never "
        "profile-scoped. Installed third-party code; not regenerable.",
        False,
    ),
    # ``shared`` is cross-profile state, and that is the whole of what the name means: the
    # credential stores the user manages beside the cross-profile databases the profiles share.
    # It does NOT mean "never moved" — the stores themselves are held at the root by
    # ``DATA_ROOT_IDENTITY_FILES`` below, and a category purpose that forbade a placement row
    # would only have been contradicted by the first one written.
    Category("shared", "Cross-profile state the user manages: the shared credential stores and the shared state database.", False),
    # NOT disposable, and the reason is the same one the profile-side ``backups`` row gives,
    # only sharper here because of what this side's directory actually holds on a real home.
    # Every snapshot in it is the ONLY copy of something: the quick snapshots are written by
    # ``hermes_cli.backup.create_quick_snapshot`` through ``sqlite3.backup()`` precisely because
    # they are copies and not mirrors of the live databases, nothing re-derives them, and the
    # full zip archives under the same directory are the operator-recoverable copies the update
    # pipeline prunes by name prefix rather than replicating anywhere. The flag has two readers
    # -- the generated page's "Disposable" column and one assertion in the contract tests -- so
    # the whole cost of choosing wrong is a published page telling an operator that deleting
    # this directory is free when, on this machine, it is the only surviving copy of one
    # profile's kanban database. "Copies of regenerable things" is not the same sentence as
    # "regenerable": the kanban store is live data, and the backup is the only thing standing
    # between a mistake and its loss.
    #
    # Declared here rather than relocated under ``kanban/`` because BOTH owners resolve through
    # the contract and already agree on this spelling: the writer is
    # ``hermes_cli.backup._QUICK_SNAPSHOTS_DIR`` and the full-archive writer derives the same
    # ``_PRE_UPDATE_BACKUPS_DIR`` off ``get_default_hermes_root()``, and the reader is
    # ``restore_quick_snapshot`` replaying paths relative to that root. A relocation row would
    # have to be repointed in every one of them, and a snapshot whose manifest recorded the
    # other spelling would land outside the directory the reader scans.
    Category(
        "backups",
        "Operator-recoverable copies at the data root: full pre-update and pre-migration "
        "archives, and quick snapshots of cross-profile state. Each is the only copy; "
        "nothing regenerates them.",
        False,
    ),
    Category("cache", "Regenerable cross-profile data. Safe to delete.", True),
    Category("state", "Cross-profile runtime state: the backup slot, install id and the TUI's boot hint.", True),
    # ``logs`` at the DATA root, forced into existence by the update pipeline's receipts:
    # ``hermes_cli.update_receipt`` and ``pm.receipt`` write ``<data root>/logs/update_receipts/``
    # because an update is an operation of the whole INSTALLATION -- its plan, its code
    # identity and its fleet matrix span every profile -- so one install-wide story has no
    # single profile home to live in. The desktop app reads ``latest.json`` off this same
    # root, and the per-profile spelling is the legacy one this series repoints the writers
    # away from. Disposable in the same sense the profile-side ``logs`` row is: losing the
    # history costs a post-mortem, never an artifact.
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

# Non-disposable first, then disposable, because that is the order a reader wants to read
# them in and the order that makes the ``disposable`` column readable at a glance: everything
# above this line has to be there, everything below it can be re-fetched or rebuilt.
INSTALL_CATEGORIES: tuple[Category, ...] = (
    # NOT disposable, and not because it holds data: this is the CHECKOUT, so the install root
    # without it is not an install. ``pm.paths`` resolves ``HERMES_INSTALL_ROOT`` and falls back
    # to the tree the running interpreter was imported from, which is
    # ``<install root>/hermes-agent`` on every layout the installer produces.
    Category("hermes-agent", "The source checkout this install runs. Not regenerable: it IS the install.", False),
    # The one category on this side that a HUMAN writes into, and the reason the install side is
    # not simply "the other side with different names". ``.agents/skills/`` is where Hermes'
    # own agent skills live, which makes it user content by any definition the profile side
    # uses -- sitting inside a tree that is machine-owned, recreated by the installer, and the
    # wrong thing to point ``HERMES_HOME`` at. It is declared HERE, in the tree it is actually
    # in, rather than relocated under a profile home: no writer in this tree constructs that
    # path, so moving it would put the skills somewhere nothing looks.
    #
    # Which means the honest reading of this row is a question, not an answer. A reinstall
    # that wipes the install root takes user-authored skills with it, and moving ``.agents/``
    # into the data root would fix that at the cost of every reader of the literal path. The
    # decision belongs to whoever owns the install; the contract's part is to have made the
    # directory a DECLARED category of the root it occupies, so the validator reports it
    # rather than calling the tree untidy.
    Category(".agents", "Hermes' own agent directory: user skills, plugins and agent state.", False),
    # NOT disposable, and the reason is narrower than it looks. These are the launcher shims on
    # PATH, and re-running the installer does put them back -- but the interval between deleting
    # them and reinstalling is an interval in which ``hermes`` is not on PATH, so every command
    # the operator could run to fix it is the command that is missing. "Regenerable, do not
    # delete" and "disposable" are not the same sentence.
    Category("bin", "Installed launcher shims on PATH. Recreated by re-running the installer, not by deleting.", False),
    # Below this line everything is re-fetched or rebuilt, so the flag can be cheap.
    Category("tools", "Managed language runtimes (Python, Node) downloaded per install.", True),
    Category("installs", "Staged install payloads, one per resolved commit.", True),
    # NOT ``scratch``, and this row used to claim it was. The old purpose string said "and
    # cache/scratch — the TMPDIR target every process and child inherits", and the comment
    # argued that scratch "cannot be a profile's". Both halves were wrong about where the
    # directory lives: ``hermes_constants.get_scratch_dir()`` resolves from
    # ``get_hermes_home()`` -- PER-HOME -- and ``apply_scratch_tmp_env`` deliberately
    # RE-DERIVES ``TMPDIR``/``TMP``/``TEMP`` for each child off that child's own ``HERMES_HOME``,
    # keyed by the ``HERMES_SCRATCH_DIR`` marker env so it can recognise its own earlier export.
    # So ``scratch/`` is a PROFILE-side name (``:64`` above), and on this machine the live
    # directory holding the ``.last_prune`` stamp ``hermes_constants._prune_scratch_dir_once``
    # touches is ``profiles/default/cache/scratch``; the install-side ``cache/scratch`` was empty.
    #
    # Per-home is the correct design, and the four costs of moving it here are the argument:
    #   * five profiles sharing one temp dir collide for any tool writing a fixed filename;
    #   * one profile's idle-pruner (``prune_scratch_dir``, 24h) reaps another profile's LIVE
    #     output, because the pruner walks whatever root it is handed;
    #   * ``apply_scratch_tmp_env``'s entire re-home mechanism becomes dead code -- which is the
    #     tell that a "simplification" is aimed at the wrong directory;
    #   * in-flight tool output would sit inside a category this table marks disposable, so a
    #     wipe of regenerable cache could pull the rug out from under a running process.
    #
    # The empty install-side ``cache/scratch`` this left behind was deleted rather than declared:
    # a row would buy no coverage (the validator reads the home ROOT and nothing below it) and
    # would re-assert the false claim that scratch is machine-wide. Nothing creates it any more.
    Category("cache", "Install-side cache: partial downloads, uv cache and build stamps. Per-home scratch lives under each profile's cache/, not here.", True),
    # The machine's diagnostics, deliberately NOT per-profile: these name the machine and the
    # install, and a log that belongs to no single profile has no profile home to live in.
    Category("logs", "Machine diagnostics that belong to no single profile: desktop.log.", True),
)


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
    PROFILE: (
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
    DATA: (
        DeepEntry("logs/update.log", DEEP_FILE,
                  "The update's tee log when stdout carries no log stream (hermes_cli.update_cmd)."),
        DeepEntry("kanban/boards", DEEP_SUBTREE,
                  "One directory per kanban board, each holding its own kanban.db."),
        DeepEntry("runtimes/llamacpp", DEEP_SUBTREE,
                  "Machine-scoped llama.cpp presets and server state."),
        DeepEntry("profiles/*", DEEP_SUBTREE,
                  "Profile homes: the child is the profile's name, chosen by the user."),
    ),
    INSTALL: (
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
    PROFILE: (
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
    DATA: (),
    # The install root's ``cache/`` and ``tools/`` are PARTIAL DOWNLOADS and the runtimes the
    # install fetched for itself -- a third and fourth meaning, and the reason two roots already
    # disagreeing about one name is a reason to declare rather than infer. Nothing below the
    # install root is a second-level grouping today either; the table is here so the first one is
    # declared rather than discovered.
    INSTALL: (),
}

_CATEGORIES: dict[str, tuple[Category, ...]] = {
    PROFILE: PROFILE_CATEGORIES,
    DATA: DATA_ROOT_CATEGORIES,
    INSTALL: INSTALL_CATEGORIES,
}

# Home-root entry -> category-relative home, grounded in a real inventory of a
# populated home rather than in what the docs claimed. Forward slashes, first
# segment is the owning category.
PROFILE_ROOT_ENTRIES: dict[str, str] = {
    # NOT here: ``.migrated-from-root.json``. See :data:`UNMANAGED_ENTRIES` for why — the short
    # version is that the file is OURS and the layout does not manage it, so the engine has no
    # opinion about where it lives and the validator is forbidden from reporting it.
    "local-patches.stamp": "state/local-patches.stamp",
    ".skills_prompt_snapshot.json": "cache/prompt-snapshot.json",
    "models_dev_cache.json": "cache/models/models_dev.json",
    "models_dev_cache.etag": "cache/models/models_dev.etag",
    "provider_models_cache.json": "cache/models/provider.json",
    "ollama_cloud_models_cache.json": "cache/models/ollama_cloud.json",
    "context_length_cache.yaml": "cache/models/context_length.yaml",
    # The other half of ``SUBCATEGORIES[PROFILE]``'s ``cache/models``: seven files that were
    # loose in ``cache/`` and are the reason the grouping had to be DEFINED rather than merely
    # noticed. ``cache/models/`` existed only because each of these happened to be a home-root
    # entry that got a row pointing into it, which made the split a coincidence of arrival
    # order instead of a statement -- and the split did not track model-ness at all, with
    # ``prompt-snapshot.json`` (not model-related) loose in ``cache/`` while
    # ``context_length.yaml`` (entirely model-related) sat in ``cache/models/``. These seven
    # are model-related and were on the wrong side of that line.
    #
    # They are rows on ``PROFILE_ROOT_ENTRIES`` rather than members of a second placement
    # table, so the resolver, the migration and the validator all reach them by the one
    # mechanism they already use. What :data:`SUBCATEGORIES` adds is the GROUPING: which of
    # those rows belong together, and why -- a question the path strings cannot answer.
    "openrouter_model_metadata.json": "cache/models/openrouter_model_metadata.json",
    "endpoint_model_metadata.json": "cache/models/endpoint_model_metadata.json",
    "reasoning_caps.json": "cache/models/reasoning_caps.json",
    "nous_recommended_cache.json": "cache/models/nous_recommended_cache.json",
    "model_catalog.json": "cache/models/model_catalog.json",
    "openrouter_curated_catalog.json": "cache/models/openrouter_curated_catalog.json",
    # Not on any disk this was written against, and declared anyway: the router provider's
    # catalog is the seventh of the same shape, and a row that appears only once the file
    # does is a row that gets written by whoever finds the bug.
    "router_catalog.json": "cache/models/router_catalog.json",
    # The NON-model half of ``cache/``, declared so the category stops being half-declared.
    # Each of these is a home-root entry the code spells ``<home>/cache/<name>``, which is the
    # shape the contract could not see for the same reason the ``gateway*`` names were
    # invisible: a destination written at a call site instead of resolved from a row.
    #
    # ``oauth_heal_clean.json`` is the one that makes ``cache``'s own purpose string wrong, and
    # it is declared here rather than moved because the fix belongs to that string and the
    # operator deferred it. The file is written mode 0600 and its own comment says why: it
    # records a fingerprint of the CREDENTIAL STORES, so its content names credential-store
    # paths. ``cache`` is documented as "safe to delete; nothing is lost", and
    # ``hermes_cli.backup._KEPT_CACHE_SUBDIRS`` already contradicts that by carving six
    # subdirectories back out of the archive -- so a category that holds credential-adjacent
    # material is already contradicting its own published sentence, and this row is the
    # evidence rather than a new problem. Recorded, not fixed, on purpose.
    "oauth_heal_clean.json": "cache/oauth_heal_clean.json",
    "plugin_toolset_keys.json": "cache/plugin_toolset_keys.json",
    "schema_columns.json": "cache/schema_columns.json",
    "tool_discovery_cache.json": "cache/tool_discovery_cache.json",
    # Local measurements keyed by endpoint, NOT provider catalogs: ``local_endpoint_probes.json``
    # ("was this base_url reachable at time T") and ``image_token_costs.json`` ("what did this
    # model@host actually charge per image"). Both stay loose in ``cache/`` rather than joining
    # the ``cache/models/`` grouping (see _SUBCATEGORIES): the grouping holds fetched catalogs
    # and capability metadata, and these two are learned locally by this process.
    "local_endpoint_probes.json": "cache/local_endpoint_probes.json",
    "image_token_costs.json": "cache/image_token_costs.json",
    # Two empty-directory writers. They are rows because a directory a subsystem ``mkdir``s on
    # first use is a name the contract should account for, and because ``merge_tree`` treats an
    # extensionless entry as a directory and merges it as a unit -- the browser-use profile dir
    # holds a locked SQLite store, and interleaving two of those by timestamp is the failure
    # the unit rule exists to prevent.
    "browser-use": "cache/browser-use",
    "terminal": "cache/terminal",
    # NOT here: ``cache/.uv_self_update_stamp``. It is a 0-byte file present in a populated
    # home with NO writer anywhere in the tree and no reader (``rg uv_self_update_stamp`` finds
    # nothing outside the file itself) -- whatever wrote it was retired and left the stamp
    # behind. It is recorded as DEAD rather than declared, because declaring it would put a
    # name nobody creates into the contract's list of things Hermes does, and a row with no
    # writer is how a table starts asserting futures. It also cannot be a ``DerivedEntry``: the
    # contract has no notion of a dotfile inside a category for the same reason
    # ``gateway.loop-tick.<pid>.sock`` gets no row.
    #
    # Nothing here deletes it. It is 0 bytes and costs nothing, and an operator deciding what
    # a stray file in their own home is entitled to do that themselves.
    "sticker_cache.json": "state/sticker_cache.json",
    "processes.json": "state/processes.json",
    "channel_directory.json": "state/channel_directory.json",
    "channel_aliases.json": "state/channel_aliases.json",
    "gateway_state.json": "state/gateway_state.json",
    "gateway_voice_mode.json": "state/gateway_voice_mode.json",
    # Unpinned from ``PROFILE_IDENTITY_FILES`` once every reader grew a new->legacy ladder;
    # each row names the ladder that already reads it.
    "state.db": "state/state.db",  # ``hermes_state._STATE_DB_CANDIDATES``
    ".env": "state/.env",  # ``hermes_constants._ENV_FILE_CANDIDATES``
    "auth.json": "state/auth.json",  # ``hermes_cli.auth._AUTH_STORE_CANDIDATES``
    # The gateway's own liveness and shutdown evidence, under ``state/`` where the code has
    # always written it. A survey of one populated profile home found 24 ``gateway*``
    # artifacts and only 6 declared as rows; these three were among the 18 the validator
    # STRUCTURALLY could not see, because each is spelled as a ``joinpath`` off the home rather
    # than as a name any table resolves. The contract already held ``state/`` as a category and
    # these files as its members -- what was missing was the row, and the row is what lets a
    # reader resolve by NAME instead of re-spelling the destination. That is the difference
    # this table exists to make: a name declared once and looked up, rather than a destination
    # copied into six call sites that can each drift.
    #
    # ``gateway.heartbeat`` is the 30s OFF-LOOP RSS/MemAvailable sample
    # (``gateway.shutdown_watchdog.write_loop_heartbeat``) and the first half of the two-witness
    # liveness probe (``hermes_cli.gateway.probe_gateway_loop_liveness``). It is evidence about
    # the running process rather than a log line: staleness alone proves nothing, because the
    # write moved off the loop it is meant to report on, and the loop-tick socket is what
    # confirms schedulability. ``gateway.lifecycle.json`` is the durable termination-reason
    # sentinel (``gateway.lifecycle_ledger``): a previous ``phase == "running"`` is an unclean
    # death, and the heartbeat supplies the enrichment, so this file is an INPUT to the
    # forensics ledger rather than a receipt of it. ``gateway.start-attestation.json`` is the
    # one-shot record of which PIDs a ✓ vouched for, so a death AFTER the polling CLI exits is
    # reported by the NEXT invocation instead of silently passing; the updater's cold-start
    # resume consumes it across a process boundary, which is why it carries a generation.
    "gateway.heartbeat": "state/gateway.heartbeat",
    "gateway.lifecycle.json": "state/gateway.lifecycle.json",
    "gateway.start-attestation.json": "state/gateway.start-attestation.json",
    # NOT here: ``spawn-ledger.json``. It is a DATA-root artifact, declared below at
    # ``state/spawn-ledger.json``, because the two readers of it -- Desktop's attach-first
    # discovery and the updater's orphan-proof -- both resolve ONE file off the data root and
    # the Electron resolver normalises a ``profiles/<name>`` home back UP to the root holding it
    # (``apps/desktop/electron/data-paths.mjs``). Per-profile copies would need a reader that
    # enumerates them, and neither reader has one. See the ``DATA_ROOT_ENTRIES`` row.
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
    # The gateway's own diagnostics, under ``logs/`` beside every other log. Same argument as
    # the ``state/`` gateway rows above: the bytes were already in the right place and the
    # contract could not see them, because a log is opened as ``<log_dir>/<name>`` and never
    # resolved from a name any table holds.
    #
    # The naming itself is the reason this was invisible: five of the six spell the compound
    # with a hyphen (``gateway-exit-diag``) or as one word (``gateway_faulthandler``), and only
    # the pair the logging subsystem owns uses the dot. A grep for ``gateway.log`` found one of
    # six, so declaring them by name is the only way the category can be checked at all.
    #
    # ``gateway.log`` is the component handler ``hermes_logging.setup_logging`` installs for
    # ``mode="gateway"``; ``gateway.error.log`` is the launchd backend's timestamped stderr sink
    # (macOS only -- systemd and the Windows task inherit their own streams).
    "gateway.log": "logs/gateway.log",
    "gateway.error.log": "logs/gateway.error.log",
    # ``gateway-exit-diag.log`` is written by TWO owners on purpose: the CLI's
    # ``_make_exit_diag`` recorder and ``lifecycle_ledger._append_exit_diag``. One owner is not
    # enough, because the death the file exists to explain is precisely the one that happened
    # before the CLI's recorder was ever installed. ``gateway-shutdown-watchdog.log`` holds the
    # faulthandler dump the hard-exit backstop writes when the asyncio drain is wedged --
    # best-effort, and the only record of a shutdown that never completed. The two Windows
    # names below are the stdout/stderr sidecars the windowless service paths use when
    # ``sys.stderr`` is None (a VBS or ``pythonw`` launcher): ``gateway_faulthandler.log`` for
    # the SIGUSR2/stack dump, ``gateway-stdio.log`` for a stray ``print()``, because with
    # DEVNULL a gateway killed moments after respawn left zero trace at all.
    "gateway-exit-diag.log": "logs/gateway-exit-diag.log",
    "gateway-shutdown-watchdog.log": "logs/gateway-shutdown-watchdog.log",
    "gateway_faulthandler.log": "logs/gateway_faulthandler.log",
    "gateway-stdio.log": "logs/gateway-stdio.log",
    # A RENAME into a declared category, and deliberately NOT one of the ``name -> name``
    # identity rows further down: the old spelling carried an underscore where the category
    # spells a hyphen, so the destination is a DIFFERENT name and a copy at the root is a home
    # the migration has not reached, not a conforming one. That is why the validator reports it
    # as ``misplaced``, and why that is the honest verdict: ``migrate_category_root(home,
    # category="pending-messages")`` relocates this row like any other, so while the name sits
    # at the root there IS work left to do. Declaring it a category instead would exempt the
    # root spelling from the check entirely -- and the thing that could write a stray
    # ``pending_messages/`` back to the root would then go unreported: silence bought with a
    # row that was already right, paid for with the bucket that catches a genuinely scattered
    # file.
    "pending_messages": "pending-messages",
    "plugin-update-checks": "cache/plugin-update-checks",
    # NOT here any more: ``source-checks``. It was a PROFILE ``cache`` row and is a DATA ``cache``
    # row now, at the same ``cache/source-checks`` spelling -- see the ``DATA_ROOT_ENTRIES`` row
    # for why the axis that separated the copies was the home, not anything about the answer.
    # The memo is memoized per INSTALL (its filename is the install's id) and shared by every
    # profile through the data root, so a per-profile copy is a leftover rather than a second live
    # location. Dropping the row here leaves those copies behind SILENTLY, and the validator
    # cannot report them: ``check_home`` reads the home ROOT only -- one ``iterdir()``, and every
    # bucket built from those names -- so ``<profile>/cache/source-checks/`` is neither
    # ``misplaced`` nor ``undeclared``, and nothing walks into a category to change that (the
    # junctions ``lsp`` and ``pets`` really are are why). Nothing reads the copies and nothing
    # moves them either; each is one ~600-byte TTL memo, and there is no report saying they are
    # there. That is the cost of the move, stated rather than papered over.
    "sandboxes": "runtime/sandboxes",
    "terminal-sessions": "runtime/terminal-sessions",
    "spawn-trees": "runtime/spawn-trees",
    "bot-desktop": "runtime/bot-desktop",
    # Ten rows whose destination's first segment is ``platforms``. ``platforms`` is in
    # ``hermes_cli.layout_migration.RELOCATED_PROFILE_CATEGORIES``, so the profile pass walks this
    # category and a root copy is moved on the next run rather than reported ``misplaced`` forever.
    # That holds because every reader of these ten now resolves the contract row instead of joining
    # the root spelling; the tuple entry is the last step of that repointing, not a substitute for it.
    #
    # NOT here: ``bot_relay``. It looks like the eleventh member of this group and is not: nothing
    # reads a per-profile ``<profile>/bot_relay/``. Its only reader, ``tools/bot_relay.py::relay_root``,
    # resolves the DATA row below — and plain-joins any root that is not the data root, so its callers
    # climb first: the writer goes through ``tools.bot_mode_probe._hermes_root`` and so does the
    # watcher that consumes the outbox (``tui_gateway/change_watcher.py::_bot_relay_outbox_sig``). A row
    # here would declare a position no reader consults, which is how a table starts asserting futures
    # (the same argument the ``cache/.uv_self_update_stamp`` note above makes). The DATA row is the real
    # one; do not "restore" this name from it.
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
    # The per-user members of the Google OAuth set, which the rows above do NOT cover: the
    # contract places the ``google_chat_user_tokens`` and ``google_chat_user_oauth_pending``
    # DIRECTORIES, and these are loose files sitting BESIDE them that the same flows write. Left
    # undeclared they are ``undeclared`` on every profile home that ever ran google-workspace
    # setup or the Google Chat ``/setup-files`` flow, which is a permanent validator failure the
    # migration can never converge.
    #
    # Declared IN PLACE (``name -> name``) rather than relocated: every writer still joins the root
    # spelling, and a row whose destination differs from its name is a relocation -- which would
    # make the profile pass move a file its writers would then recreate at the root. Moving them
    # under ``platforms/google_chat/`` is the right layout, but it belongs with the repointing of
    # those writers and with a decision on ``_ROOT_CREDENTIAL_PATHS``, which today has no rung for
    # this name at either spelling.
    "google_chat_user_token.json": "google_chat_user_token.json",
    "google_chat_user_oauth_pending.json": "google_chat_user_oauth_pending.json",
    "google_chat_user_client_secret.json": "google_chat_user_client_secret.json",
    "google_client_secret.json": "google_client_secret.json",
    "google_oauth_pending.json": "google_oauth_pending.json",
    "honcho.json": "state/memory/honcho.json",
    "mem0.json": "state/memory/mem0.json",
    # NOT here, and not on this side at all any more: ``.hermes-update-in-progress`` (and its
    # ``.mutex`` sidecar) are declared on the DATA side, pinned at the data root. They were
    # pinned HERE for a reason that has since turned out to be the wrong half of the truth —
    # see ``DATA_ROOT_IDENTITY_FILES`` for why the data root is where every owner already looks.
    ".update_check": "state/update_check",
    ".hermes_history": "state/history",
    "moa-traces": "cache/moa-traces",
    "telemetry": "state/telemetry",
    # Two home-root ``gateway*`` names that DO relocate, which is a different decision from the
    # four pinned in ``PROFILE_IDENTITY_FILES`` below and is argued there. The short version:
    # every reader and writer of each of these two is in this tree, so repointing them is a
    # one-line change in the same commit -- which is the whole test the pinned four fail.
    #
    # ``.gateway-launchd-unsupported`` is the macOS-only receipt that launchd cannot supervise
    # this host (exit 5/125, macOS 26+). It is written by the fallback that starts the gateway
    # detached instead, cleared on a successful bootstrap, and read by exactly one accessor
    # (``hermes_cli.gateway_launchd._launchd_unsupported_marker_exists``, for
    # ``launchd_status()``) -- so it is runtime state about the CURRENT boot and ``state/`` is
    # its home. A Windows home never has one, and a macOS home still holding one at the root
    # reports ``misplaced`` until the migration runs, which is the honest verdict.
    ".gateway-launchd-unsupported": "state/.gateway-launchd-unsupported",
    # ``gateway_migration.json`` is the manifest of an UNFINISHED standalone->multiplex
    # migration, and it is NOT disposable in the sense the word usually carries on this page.
    # It is what a re-run reads to RESUME rather than start over, so losing it costs the
    # parked-profile bookkeeping and a second fleet restart: the migration still converges,
    # it just redoes the work and re-parks what it had unparked. It is runtime state about an
    # operation in flight, which is precisely what ``state/`` is, and its only accessor is
    # ``hermes_cli.gateway_migrate._manifest_path`` -- the updater's
    # ``maybe_auto_migrate_after_update`` reads it through that same one.
    "gateway_migration.json": "state/gateway_migration.json",
    # The ``name -> name`` rows below are the categories themselves (identity mapping), and they
    # are the ONLY rows here that are one. A declared category is exempt from the misplaced
    # bucket by its own name, so a row that renames an entry INTO a category (``pending_messages``
    # -> ``pending-messages``) must keep a different destination spelling to stay a relocation --
    # see the comment on that row. These carry no placement decision, but listing them means the
    # validator sees every declared category as a declared root entry and cannot report one as
    # undeclared.
    # ``checkpoints`` is NOT one of the ``name -> name`` category identity rows and cannot be:
    # it is a category no longer, and a row that places an entry INTO a category
    # (``pending_messages`` -> ``pending-messages``, above) must keep a DIFFERENT destination
    # spelling to stay a relocation -- a declared category is exempt from the ``misplaced``
    # bucket by its own name, so the identity spelling would exempt the home-root copy from the
    # check entirely. Declaring the destination exempt would buy that silence with a row that
    # was already right, and pay for it with the bucket that catches a genuinely scattered
    # store: an unmigrated home would report clean while its checkpoints sat in a directory the
    # contract no longer describes.
    #
    # Two segments, not one, and the two-segment destination is what makes this a RELOCATION
    # rather than a category-root move: ``category_relocations`` reads the merge mode off the
    # NAME (``checkpoints`` has no extension, so ``mode="unit"``) and the whole git object store
    # moves as one unit. A snapshot present in both places is the same store already unpacked in
    # both, and interleaving two copies by timestamp would leave a store that looks complete and
    # is not -- so the destination's copy wins and the source's is drained, the same rule
    # ``state-snapshots`` below documents for the pre-merge root spelling.
    "checkpoints": "backups/checkpoints",
    "memories": "memories",
    # The bundled-skills opt-out marker, in the category its content is about. Its readers are
    # ``tools/skills_sync.sync_skills`` (the seeding gate) and ``is_bundled_skills_opt_out``, plus
    # ``hermes_cli.profiles.has_bundled_skills_opt_out``; its writers are ``profile create
    # --no-skills`` and ``hermes skills opt-out``. ``get_hermes_home_path`` honours a populated
    # ROOT copy, so a home whose migration has not run keeps its opt-out.
    ".no-bundled-skills": "skills/.no-bundled-skills",
    "skills": "skills",
    "plugins": "plugins",
    "cron": "cron",
    "hooks": "hooks",
    "logs": "logs",
    "sessions": "sessions",
    "backups": "backups",
    # The category identity rows above are the ``name -> name`` spelling. This one is a RENAME:
    # ``state-snapshots`` is no longer a category, it is the directory a profile's quick
    # snapshots live in, and its home is ``backups``. So the destination is a DIFFERENT name and
    # a copy at the root is a home the migration has not reached, not a conforming one -- which
    # is exactly what keeps the root spelling reportable as ``misplaced`` rather than exempt
    # (same argument as ``pending_messages`` below).
    #
    # It points at the category root and NOT at ``backups/state-snapshots``, and that is the
    # merge rather than a second spelling of the old one: the source tree's own entries are the
    # snapshots, so moving the TREE into ``backups/`` lands each snapshot at
    # ``backups/<snapshot-id>/`` beside the archives, which is one place to look. It also fixes
    # the merge rule without a special case -- ``category_relocations`` reads the mode off the
    # entry's name, and a name with no filename extension is a directory, so this row already
    # carries ``mode="unit"``. A snapshot present in both trees is the same snapshot, not two:
    # the destination's copy is authoritative and the source's is dropped whole, which is right
    # for a directory holding a ``state.db`` image and the manifest that describes it. Merging
    # those by timestamp would pair one snapshot's database with another's manifest.
    "state-snapshots": "backups",
    "lsp": "lsp",
    "desktop": "desktop",
    # PER-PROFILE BY CONSTRUCTION, and the row is here precisely to say it does not move.
    # ``hermes_cli.gateway_windows.get_task_script_path`` anchors the directory to the ACTIVE
    # profile's home, ``get_task_name`` suffixes the filename per profile, and
    # ``hermes_service_roots`` (``:132-136``) uses the literal ``<home>/gateway-service`` path
    # as an OWNERSHIP classifier: a scheduled task is Hermes's only if its binary path starts
    # under one of those roots. Folding it into a shared location would therefore let one
    # profile's ``uninstall`` delete another profile's launcher -- which is the exact hazard
    # ``hermes_cli.gateway_windows_legacy._targets_this_home`` exists to prevent, and whose own
    # docstring is the sentence: the bare name is also the live identity of the default profile.
    # A shared directory would make that discrimination impossible rather than merely fiddly.
    #
    # And within it, ``Hermes_Gateway[_sfx].cmd`` is dead content on a LOAD-BEARING path: every
    # launcher derives its ``.vbs`` from the ``.cmd``'s PATH with ``with_suffix`` and then reads
    # the ``.vbs``, so the ``.cmd``'s own bytes are read by nothing at all. It is recorded here
    # rather than deleted -- the path is what the Scheduled Task and the Startup entry point at,
    # and a per-profile install is expected to leave a launcher pair behind -- but nothing should
    # later read those bytes expecting them to be the source of truth.
    "gateway-service": "gateway-service",
    "skins": "skins",
    "pets": "pets",
    # The desktop/TUI profile-asset store (avatars); see the category row.
    "assets": "assets",
    "pastes": "pastes",
    "pending": "pending",
    # Three ``name -> name`` rows for directories that are declared categories and are NOT
    # relocated. They sit beside the identity rows above for the same reason those do: every
    # reader resolves them as a bare literal off the home, so a destination spelled here would
    # be a claim about code this table cannot see. Listing them means the validator sees them as
    # declared rather than reporting a name the codebase provably writes.
    #
    # ``workspace`` and ``home`` are the two documented extras of
    # ``hermes_cli.profiles._PROFILE_DIRS`` -- a profile is CREATED with both directories, which
    # is why they are on disk in profiles that have never run the google_meet plugin. Neither has
    # a placement row and neither should grow one: ``workspace`` holds user-authored trees the
    # plugin cannot re-create, and ``home`` is the container-subprocess HOME an out-of-tree
    # container image binds by path.
    "workspace": "workspace",
    "home": "home",
    # ``.curator_backups`` is the ledger blob store, not the curator's snapshot directory -- see
    # the category row for why the shared name is a trap and why both owners are left alone.
    ".curator_backups": ".curator_backups",
    "scripts": "scripts",
    "platforms": "platforms",
    "cache": "cache",
    "state": "state",
    "runtime": "runtime",
    # The credential vault, declared in place -- see its category row. The row is here so a
    # reader sees a name the code provably writes as declared rather than as a regression.
    "vault": "vault",
}

DATA_ROOT_ENTRIES: dict[str, str] = {
    "kanban.db": "kanban/kanban.db",
    # NOT here: ``desktop-build-stamp.json`` and ``web-ui-build-stamp.json``. A build receipt
    # records what a build produced and is overwritten by the next one, and what it produced is
    # the INSTALLATION — ``apps/desktop/release/`` inside the checkout, never a byte of user
    # data. The data root is user data (``get_default_hermes_root()``), so a desktop build
    # receipt kept the APP_DATA/USER_DATA split inverted: re-homing ``HERMES_HOME`` moved a
    # statement about files that live under ``get_install_root_dir()``. They are therefore
    # machine payload — ``hermes_cli.layout_migration.MACHINE_PAYLOAD`` carries them from
    # ``<data root>/cache/<name>`` to ``<install root>/cache/<name>``, beside the install's
    # other caches — and ``hermes_cli.gui_uninstall`` reads the desktop one off the install root.
    #
    # They are NOT contract rows here on purpose, and the install side that now exists is why
    # that is a gap rather than a resolution: a row on ``DATA_ROOT_ENTRIES`` is a statement
    # about the data root, and these two name files that live on the install root. The install
    # side's ``cache`` category is where they belong, and they are absent from it because this
    # commit's scope is the plain install-root files. Declaring them here instead is what put
    # the same name in two tables answering for two different roots — the contradiction
    # ``DATA_ROOT_IDENTITY_FILES`` already documents at ``active_profile``.
    "shared-state.db": "shared/shared-state.db",
    # The spawn ledger, and it is HERE because its readers are here. Two of them exist and
    # neither can enumerate profiles: Desktop's attach-first discovery reads the ledger RAW,
    # off its own resolved home, in ``apps/desktop/electron/host-backend-attach.ts``
    # (``spawnLedgerPath``, called from ``main.ts``) with the filename exported by
    # ``backend-discovery.ts`` -- and that resolver normalises a profile home UP to the root
    # holding it, so it already looks in the DATA root; and the updater's orphan-proof rung
    # (``hermes_cli.update_cmd`` -> ``process_identity.ledger_entries`` ->
    # ``_ledger_reapable_backend_pids``) proves a survivor from ``(pid, create_time)`` and needs
    # every install-wide backend in one answer. A per-profile copy would need a reader that
    # enumerates ``profiles/``, and neither reader has one; that is the whole argument, and it
    # is a statement about readers rather than about which root feels tidier.
    #
    # Each entry names the profile that SPAWNED the process (``LedgerEntry.profile`` /
    # ``hermes_home``), so one file holding many profiles' rows loses nothing a per-profile file
    # would have kept -- ``ledger_entries`` filters on ``install`` and callers filter on profile.
    #
    # ``state/`` and not the data-root bare spelling: it is declared, so the validator reports a
    # copy still at the root as ``misplaced`` and the data-root category pass moves it, rather
    # than the file being invisible to the contract at the one position the contract can speak
    # about. It is deliberately NOT pinned at the root the way ``.hermes-update-in-progress``
    # is, and the difference is the reader set: the update marker has nine owners in Rust,
    # TypeScript, PowerShell and bash that this table cannot repoint, while every reader of the
    # ledger resolves the DATA root already -- so a row here is a declaration, not a split.
    # ``hermes_cli.process_identity._ledger_path`` resolves it by explicit join rather than
    # through ``get_data_root_path``, so no reader adopts the root-while-populated legacy
    # spelling; the row is the migration and validation surface, not a second writer.
    "spawn-ledger.json": "state/spawn-ledger.json",
    # The update memo, and it is HERE for the same reason the ledger is, arrived at by the same
    # argument: one file per INSTALLATION, read and written by every profile. The memo is keyed on
    # ``(root, head, origin, branch, channel, embedded, branchOverride)`` -- ``home`` used to be in
    # that tuple too, and it was the only field of the nine that does not change the ANSWER. Every
    # other field is either the checkout being compared or user-config a profile may set
    # differently (``updates.channel`` in the profile's own ``config.yaml``; the Desktop branch
    # setting), so those keep separating profiles that genuinely differ. ``home`` split one answer
    # into N copies that were byte-identical apart from the field naming the copy.
    #
    # The file NAME is the install's own id (``hermes_cli.update_channel.install_id``), so it was
    # already an install-wide filename living in a per-profile directory: the placement contradicted
    # the key. The reader is ``hermes_cli.source_check.check_for_updates``, and it resolves through
    # ``get_data_root_path`` like every other data-side name -- no profile enumeration anywhere.
    #
    # It is a ``cache`` row and not a ``state`` one: it is a regenerable answer with a 24h TTL, and
    # deleting it costs one update probe. Declared on the DATA side, ``category_relocations``
    # relocates a populated root copy through the ordinary data-root ``cache`` pass, so an install
    # whose memo still sits at the data root is moved, not stranded.
    "source-checks": "cache/source-checks",
    "bot_relay": "platforms/relay",
    # NOT here: ``install_id``. The install root owns this name IN PLACE --
    # ``INSTALL_ROOT_ENTRIES["install_id"] = "install_id"``, with the identity lock beside it as
    # the ADJACENT row there -- and ``hermes_cli.layout_migration.MACHINE_PAYLOAD`` already
    # carries it off the data root, the same pass and the same ``merge="date"`` rule the two build
    # receipts above get. A data-side row claiming ``state/install_id`` was therefore a declaration
    # with no pass on either side to honour it, and the two root arrangements fail it differently:
    #
    # * on a SPLIT install the machine pass MOVES the file, so the row names a position nothing
    #   occupies and no reader ever consults it -- the defect is invisible exactly where the tree
    #   looks healthy;
    # * on a SINGLE-TREE install the two roots are the same path, so the machine pass returns at
    #   once with nothing to converge and the data pass DROPS the row
    #   (:data:`layout_migration.INSTALL_ROOT_OWNED_ENTRIES`, derived from ``MACHINE_PAYLOAD``, is
    #   what skips it -- correctly, on the ground that one name must not have two homes). The file
    #   then sits at the root reported ``misplaced`` forever, with no pass willing to move it.
    #
    # The build stamps' argument above is this one too, and it is a gap there rather than a
    # resolution only because the install side that now exists could not yet hold plain root
    # FILES: a row on ``DATA_ROOT_ENTRIES`` is a statement about the data root, and this name is
    # filed on the install root. Declaring it here as well is what put one name in two tables
    # answering for two different roots -- the contradiction ``DATA_ROOT_IDENTITY_FILES`` already
    # documents at ``active_profile``. One row, on the side that owns the name, is the whole fix.
    #
    # The TUI's flash-free theme boot cache (``ui-tui/src/lib/themeBoot.ts``,
    # resolved against ``HERMES_HOME``). It belongs in ``state/``, not ``cache/``: it is not
    # regenerable data a user is losing anything by wiping, it is the hint the next launch
    # REPLAYS to avoid one frame of the wrong theme, and the file the TUI writes beside it on
    # every settled answer. Its own docstring calls it "a hint, never an authority" and calls a
    # failed write cosmetic — but cosmetic means "flash once", not "no answer next launch".
    "tui-theme-boot.json": "state/tui-theme-boot.json",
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
    # The install-wide receipts category, declared in place (see its category row): every
    # writer and the desktop reader resolve ``<data root>/logs`` already.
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

# Every row on this side is a ``name -> name`` row, and that is the whole point of the table
# rather than an omission. This root is not a home a layout is progressively reorganising:
# nothing here relocates, because the owners all spell these paths as bare literals off
# ``get_install_root_dir()`` and the installer rewrites the tree wholesale on update rather
# than migrating names out of it.
#
# The rows are still here, and are still load-bearing, for the reason the data side's identity
# rows give at ``active_profile``: a name that no table accounts for is one the validator
# reports as an ``undeclared`` regression. Before this side existed, pointing the validator at
# the install root produced exactly that -- it read the root through the PROFILE and DATA
# tables, so ``install_id`` was told it belonged at ``state/install_id``. Two roots, one name,
# two spellings, and a validator with no way to tell which root it had been handed. Both sides
# have since been corrected rather than one side overruled: this table declares the name where
# it lives, and ``DATA_ROOT_ENTRIES`` no longer declares a ``state/`` home for it at all, so
# neither root is handed a verdict the other contradicts.
#
# They are NOT :data:`_IDENTITY_FILES` members, which is a decision rather than an oversight.
# Pinning is for a name this commit cannot repoint, and here every owner is in this tree:
# ``hermes_cli.install_identity`` resolves ``install_id`` through ``get_install_root_dir()``,
# and the three application-shaped names below are placed by the INSTALLER rather than by code
# in this tree at all -- which is the SAME reason ``layout_migration.INSTALL_ROOT_OWNED_ENTRIES``
# declines to relocate ``install_id`` from the data side. So they are declared in place and the
# placement is recorded, which is enough to keep the validator honest without claiming a reader
# nobody consulted.
#
# ``spawn-ledger.json`` was one of these rows and is NOT any more. It is DATA-root state, declared
# at ``state/spawn-ledger.json``: every reader of it (``hermes_cli.process_identity._ledger_path``,
# the updater's orphan-proof rung, and the Electron attach ladder, whose resolver normalises a
# profile home UP to this root) already resolves the data root, so a row on this side would claim
# a placement no reader has and pin a name to a root the file is not on. A copy at the install
# root is therefore an ``undeclared`` name -- the honest verdict for a file nothing writes there.
INSTALL_ROOT_ENTRIES: dict[str, str] = {
    # The opaque per-physical-install identity, minted once and read by every profile in the
    # install (``hermes_cli.install_identity``). Its lock is the ADJACENT row in
    # ``_DERIVED_ENTRIES[INSTALL]``.
    "install_id": "install_id",
    # The installer that produced this tree. Not runtime state and not a receipt: it is the
    # thing that REBUILDS the root, so it belongs beside the tree it owns rather than in a
    # category of it.
    "hermes-setup.exe": "hermes-setup.exe",
    # The desktop's Electron main process, unpacked next to the checkout rather than installed
    # into Program Files. Same reasoning as the installer above: it is part of the application
    # the installer laid down, not something the install root has accumulated.
    "electron-main.mjs": "electron-main.mjs",
    # The installer's cache of downloaded install scripts (``install-<ref>.ps1`` /
    # ``install-<ref>.sh``), refreshed from the fresh checkout by
    # ``hermes_cli.update_cmd_windows._refresh_bootstrap_cache_scripts``. It is machine payload
    # for the same reason the installer binary above is: it exists so THIS installation can
    # re-run itself, and its whole population is keyed to the checkout it was fetched for.
    #
    # It sits at the install ROOT rather than under ``cache/`` because that is where the two
    # non-Python owners already put it and where a re-run of the installer expects to find it:
    # ``apps/bootstrap-installer/src-tauri/src/paths.rs`` (``bootstrap_cache_dir``) and
    # ``apps/desktop/electron/bootstrap-runner.ts`` (``bootstrapCacheDir``) both join the bare
    # name onto their install root. They currently join it onto ``$HERMES_HOME``, which on a
    # split install is the DATA root, so the Python refresher and the two owners that produce
    # the cache have been reading and writing two different directories; all three must resolve
    # ``<install root>/bootstrap-cache``.
    "bootstrap-cache": "bootstrap-cache",
    # The ``name -> name`` CATEGORY rows, for the reason the profile and data sides carry
    # theirs: a declared category is exempt from the misplaced bucket by its own name, so
    # listing them means every reader of this side's tables sees all seven without assembling
    # the list from two places. Ordering matches ``INSTALL_CATEGORIES``.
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

# Names that MUST stay at the home root and must never be moved. The first reason
# a name earns a place here is that ``hermes_constants._HERMES_HOME_MARKERS`` /
# ``_PROFILE_IDENTITY_MARKERS`` read it to answer "is this a Hermes home" and "is
# this a live profile". Moving one silently makes the home look like an arbitrary
# directory, and the profile stops being listed, served and resolvable with ``-p``.
#
# Identity detection is the FIRST reason, not the only one, and this table is the
# only place that can say so: "never relocate this" has to be a declaration somebody
# reads, because the alternative is a relocation whose reader nobody repointed --
# which is how a contract row and the file on disk drift apart in the first place.
# Four reasons earn a member, each spelled out at its row:
#
# 1. IDENTITY DETECTION reads it to decide a home or a profile is real.
# 2. AN OWNER OUTSIDE PYTHON reads it at the home root -- the same reason
#    ``active_profile`` is on the data side. Relocating such a name on this side's
#    say-so splits one protocol across two spellings, and every owner that was not
#    repointed keeps reading the old path in silence.
# 3. A CROSS-PROCESS HANDSHAKE exchanges it inside a TTL window, between two live
#    processes that are not the one writing the row.
# 4. ITS LOCATION IS PART OF WHAT IT IS: a path-length budget, or a bind address
#    an already-connected peer has resolved.
#
# They share one test, and it is the test that matters: the reader that breaks is
# not one this commit can repoint in the same breath as the row. A name whose every
# reader is in this tree does not belong here however short-lived it is -- see
# ``.gateway-launchd-unsupported`` in ``PROFILE_ROOT_ENTRIES``, which is
# root-resident, macOS-only and 60-second-lived, and still relocates.
PROFILE_IDENTITY_FILES: tuple[str, ...] = (
    "config.yaml", "SOUL.md",
    "profile.yaml",
    # NOT here any more: ``.no-bundled-skills``. It was pinned on the argument that its
    # location IS its meaning and both readers spelled a bare ``<home>/.no-bundled-skills``
    # literal with no ladder to grow. That argument described the readers, not the file: all four
    # are in this tree, so the marker's row in ``PROFILE_ROOT_ENTRIES`` plus
    # ``hermes_constants.get_hermes_home_path`` (which keeps a populated ROOT copy winning) gives
    # the new->legacy ladder the pinning was standing in for. It now lives in the ``skills``
    # category it describes, beside the bundle the opt-out is about.
    #
    # NOT here any more: ``state.db``, ``.env``, ``auth.json``. Unpinned once every reader
    # was repointed to a new->legacy ladder (``hermes_state._STATE_DB_CANDIDATES``,
    # ``hermes_constants._ENV_FILE_CANDIDATES``, ``hermes_cli.auth._AUTH_STORE_CANDIDATES``);
    # the relocation rows in ``PROFILE_ROOT_ENTRIES`` below are the declaration now.
    # NOT here, and this is the correction rather than a deletion: ``HERMES.md`` and
    # ``IDENTITY.md`` sat in this table on the strength of a claim that was false, and a pinned
    # name is a promise about a reader. ``_PROFILE_IDENTITY_MARKERS`` -- the constant
    # ``named_profile_has_identity`` / ``named_profile_has_servable_identity`` actually decide a
    # profile is live with -- is ``("config.yaml", "SOUL.md", "profile.yaml")`` and contains NEITHER of them. Pinning a name nothing reads
    # asserts a reader that does not exist, and this table's whole contract is that its members
    # are load-bearing; ``_PIN_REASONS`` in the contract generator duly printed
    # "Identity detection (``_PROFILE_IDENTITY_MARKERS``)" beside two names that constant does
    # not hold, so the published page was making the same false claim in a second file.
    #
    # What they actually are, in both cases, and neither is a home-root identity file:
    #
    # * Both are OpenClaw IMPORT ARTEFACTS. ``website/docs/guides/migrate-from-openclaw.md``
    #   lists ``IDENTITY.md`` with the disposition "Merge into SOUL.md" -- it is a file the
    #   converter reads out of an OpenClaw workspace and folds into the one identity file
    #   identity detection really does read. The operator deleted them.
    # * ``HERMES.md`` is a PROJECT-CONTEXT file, and a different mechanism finds it.
    #   ``agent/prompt_builder._load_hermes_md`` (``:142-147``) walks UP FROM THE CWD to the
    #   git root looking for ``.hermes.md`` / ``HERMES.md``, exactly as it does for
    #   ``AGENTS.md`` and ``CLAUDE.md``. That is a repository-scoped search with a
    #   repository-scoped answer; it is anchored to a project directory, not to a Hermes home,
    #   so a ``HERMES.md`` at a home root was never going to be found by it and was never going
    #   to decide anything about the home.
    #
    # So do not re-add them on the strength of the name or of the folder they once sat in. If
    # one of them is ever wanted back, the argument to make is about the reader that would
    # follow it, and ``_PROFILE_IDENTITY_MARKERS`` is the list to put it on.
    #
    # NOT here any more: ``.hermes-update-in-progress`` and its ``.mutex`` sidecar. They were
    # pinned on THIS side, and the reason they were pinned is the reason they moved: the
    # argument was that four non-Python owners read them at the home root, and this table
    # cannot repoint those four. True, and it was also true that every one of those four
    # resolves the root they read to be the DATA root -- ``$HERMES_HOME`` verbatim in the Tauri
    # updater and in both shims, and ``resolveDesktopHermesHome`` in the Electron desktop,
    # which normalises a profile home UP to the root holding it. Pinning them to the PROFILE
    # root therefore did not protect the cross-language contract; it broke it, because the two
    # Python sites were the only owners reading a PROFILE root while the other nine read the
    # data root, so ``hermes update`` and the desktop updater each held "the" lock in a
    # different file. They are declared at the data root now, in ``DATA_ROOT_IDENTITY_FILES``,
    # and the reason they are still PINNED there rather than relocated is the original one:
    # nine owners outside Python resolve them as a bare literal off that root and none of them
    # reads this table.

    # The gateway's POSIX control socket, and the pointer that records where a fallback copy
    # of it was bound. Both were undeclared, so a POSIX home carrying either was reported as
    # an ``undeclared`` regression -- and neither can be declared as a relocation, for a
    # reason that is about the NAME'S LENGTH and not about tidiness.
    #
    # ``gateway/control_socket.resolve_server_socket_path`` keeps the socket at
    # ``<home>/gateway.sock`` only while the whole path fits ``_MAX_UNIX_PATH`` (100 bytes, a
    # margin under the 104/108 ``sun_path`` cap). A home that is too deep gets the socket in
    # the temp dir instead, plus ``gateway.sock.path`` at the home recording where. So the
    # socket's location is a FUNCTION of how long it is: inserting ``state/`` in front of it
    # makes every path six bytes longer, which does not move a boundary -- it pushes MORE homes
    # over it and hands more homes the two-hop pointer indirection. A relocation here makes
    # the layout worse for the case the fallback exists to handle.
    #
    # And the socket is a live bind address, not a file: an AF_UNIX socket already bound and
    # listened on must keep the exact pathname its peers resolved. The migration moves a name
    # by rename, so relocating one hands every connected client an address nothing is
    # listening on while the process believes it is still serving. ``resolve_client_socket_path``
    # treats a connectable socket as liveness and falls back to a PID scan when it does not
    # answer, so the failure mode is a degraded heuristic rather than an outage -- which is
    # exactly why it is not a failure worth trading a path-length regression for.
    #
    # ``gateway.sock.path`` is pinned with it and for one more reason: it is the ONLY durable
    # record of where a fallback socket actually is, so it is written by the server and read by
    # every client, and it exists exactly when ``<home>/gateway.sock`` does NOT. Move one
    # without the other and the pointer is a file naming a socket nobody binds. Neither
    # ``resolve_server_socket_path`` nor ``resolve_client_socket_path`` is repointed, and that
    # is the point: the decision is that nothing here moves.
    "gateway.sock", "gateway.sock.path",

    # The two 60-second handshake markers that make an intentional gateway exit distinguishable
    # from an unexpected one. An unexpected SIGTERM must exit NON-ZERO so a service manager
    # revives the gateway; a deliberate ``hermes gateway stop`` or ``--replace`` must exit 0.
    # Nothing in the signal path can tell them apart -- both arrive as SIGTERM -- so the
    # STOPPER writes one of these first and the TARGET consumes it, and the content is the
    # target's pid plus its process start time (a PID-reuse guard, because the window is long
    # enough to recycle one).
    #
    # Declared ROOT-PINNED, for the same reason as the planned-stop handshake above: the writer
    # and the reader are two different live processes and only one of them is this commit.
    # ``hermes gateway stop`` writes
    # ``.gateway-planned-stop.json`` and then WAITS for the target to exit; the target is a
    # gateway process whose own code resolves the marker path independently. There is no
    # version of "repoint both readers in the same commit" -- the reader is a binary that may
    # already be running, and a home is routinely upgraded while its gateway keeps serving.
    #
    # And the failure of getting this wrong is not a stale file. ``gateway/run.py``'s shutdown
    # handler consumes ``.gateway-planned-stop.json`` once; if the file is not where the
    # running target looks, the consume misses, the deliberate stop reads as an unexpected
    # signal death, and the target exits 1 -- so systemd's ``Restart=on-failure`` and launchd's
    # ``KeepAlive`` revive the gateway the operator just stopped, and the STOPPED gateway's
    # sockets are already closed when the supervisor notices. The 60s TTL bounds how long a
    # stale marker can hurt; it does nothing about a marker the target cannot see at all. That
    # asymmetry is the decision: a short TTL makes these disposable-looking, and looking
    # disposable is exactly what they must not be judged on.
    #
    # ``.gateway-takeover.json`` is the same handshake with a different payload (the replacer
    # vouches for the target's identity) and the same reasoning, so the two travel together
    # here. Both are also read at the root, spelled as bare literals, from a signal handler
    # that must not import anything heavy (``gateway/shutdown_forensics._shutdown_context``),
    # which is a fourth reason to want the name in one place rather than two.
    ".gateway-planned-stop.json", ".gateway-takeover.json",
)

# The data root's pinned names. The first three earn the place by reason 1 above (identity
# detection reads them to decide a root is a Hermes root and which profile is sticky-active);
# the update marker and its mutex earn it by reason 2 (an owner outside Python reads them at
# the root). None has reached reasons 3 or 4, and the profile side is where those are argued. A
# data root is far more often the operator's own version-control repository, so a fourth reason
# here would need a much stronger argument than on a profile home.
DATA_ROOT_IDENTITY_FILES: tuple[str, ...] = (
    # ``MIGRATED_TO_PROFILES_DEFAULT.md`` is the pointer the default-profile move
    # writes at a root, and that move is not on this branch: nothing here creates or
    # reads it. It stays declared so the reader that move brings finds it at the root,
    # and so a home already carrying it is recognised rather than called a regression.
    # ``active_profile`` is the sticky profile pointer, read at the ROOT by
    # ``_warn_profile_fallback_once`` and ``hermes_cli.profiles._get_active_profile_marker``
    # — which is why it must NOT also appear in ``DATA_ROOT_ENTRIES`` pointing under
    # ``state/``: the two spellings cannot both be true, and the root one is the one on disk.
    "MIGRATED_TO_PROFILES_DEFAULT.md", "active_profile",
    # ``auth.json`` is the machine-wide credential store
    # (``hermes_cli.auth._global_auth_file_path`` returns ``<data root>/auth.json`` under profile
    # mode). It is held at the root by THIS table, not by the ``shared`` category above: the
    # category says what the directory is for, and its own rows are relocation rows. It was
    # undeclared until now, which meant a profile-mode install reported its own global auth store
    # as an ``undeclared`` regression — and, worse, left the ADJACENT ``auth.lock`` row below
    # with a base no table claimed.
    "auth.json",
    # The update concurrency guard and the desktop's sidecar mutex, PINNED AT THE DATA ROOT --
    # which is the correction, not a fresh decision. They sat in ``PROFILE_IDENTITY_FILES``
    # because nine owners outside Python read them at a home root, and that argument was never
    # about the profile: every one of those owners resolves the root it reads to be the DATA
    # root, so pinning them to a profile root did not protect the cross-language contract, it
    # broke it. On this machine, with ``HERMES_HOME=C:\\Users\\iDemetr\\.hermes\\current``, all
    # nine resolve ``C:\\Users\\iDemetr\\.hermes\\current``:
    #
    #   * the Tauri updater -- ``paths.rs::hermes_home`` returns ``$HERMES_HOME`` VERBATIM (no
    #     profiles redirect), so ``paths.rs::update_in_progress_marker`` and its twelve call
    #     sites in ``update.rs`` land on the data root;
    #   * both desktop-update shims -- ``scripts/desktop-update/posix.sh:79`` and
    #     ``windows.ps1:131`` both read ``$HERMES_HOME`` / ``$env:HERMES_HOME`` and nothing
    #     else;
    #   * the Electron desktop -- ``resolveDesktopHermesHome``
    #     (``apps/desktop/electron/data-paths.mjs``) normalises a ``profiles/<name>`` spelling
    #     back UP to the root holding it, so ``HERMES_HOME`` for ``update-marker.ts``,
    #     ``main.ts``, ``remote-lifecycle.ts``, ``managed-ssh-update.ts`` and
    #     ``windows-remote-lifecycle.ts`` is the data root;
    #   * the two Python sites -- ``update_lock.update_marker_path`` and
    #     ``update_stage._process_home`` -- resolve ``get_default_hermes_root()`` here, which is
    #     what closed the gap. They used to resolve ``get_process_hermes_home()`` and were the
    #     ONLY owners reading a profile root, so ``hermes update`` and the desktop updater each
    #     held "the" lock in a different file: precisely the outcome the marker exists to
    #     prevent.
    #
    # Still PINNED, not relocated under ``state/``, for the reason the argument above gives:
    # a relocation row cannot repoint nine owners in Rust, TypeScript, PowerShell and bash, and
    # a second file holding "the" update lock is the failure this name is pinned to prevent.
    # Do not re-propose the move from Python alone.
    ".hermes-update-in-progress", ".hermes-update-in-progress.mutex",
)

_IDENTITY_FILES: dict[str, tuple[str, ...]] = {
    PROFILE: PROFILE_IDENTITY_FILES,
    DATA: DATA_ROOT_IDENTITY_FILES,
    # The install root pins nothing, and that is a claim rather than an empty table. Every
    # reason that earns a place in :data:`PROFILE_IDENTITY_FILES` is about a reader this commit
    # cannot repoint in the same breath as the row: an identity detector, an owner outside
    # Python, a live handshake, or a path that is part of what it is. The install root's
    # candidates of the second kind are the three application-shaped names the INSTALLER places
    # there -- ``hermes-setup.exe``, ``electron-main.mjs`` and ``bootstrap-cache`` -- and they
    # are declined for the reason the spawn ledger used to be: pinning would assert a decision
    # about readers no Python table has consulted (the desktop's ``updater-process.ts``, the Rust
    # ``paths.rs``, the Python bootstrap-cache refresher), and a pinned name is a promise about
    # a reader. Declared in place in :data:`INSTALL_ROOT_ENTRIES` instead, which is enough to
    # stop the validator inventing a ``cache/`` destination nobody asked for.
    INSTALL: (),
}

# Names Hermes WRITES at a home root for a person -- or a machine with a text
# editor -- to read, and which no code reads back.
#
# This is a third bucket and neither existing one fits honestly:
#
# * not :data:`DATA_ROOT_IDENTITY_FILES`, because every member of THAT table is
#   read by code. The reader that makes ``MIGRATED_TO_PROFILES_DEFAULT.md`` qualify
#   belongs to the default-profile move, which is not on this branch; this receipt is
#   written by ``hermes_cli.layout_migration`` and read by nobody. Putting it in the
#   identity table would assert a reader that does not exist, and the table's whole
#   contract is that its members are load-bearing.
# * not :data:`UNMANAGED_ENTRIES`, because every member of THAT table is a name
#   Hermes neither creates nor classifies. This one is written by
#   ``hermes_cli.layout_migration`` on a run that changed something, so it is
#   Hermes's own.
#
# Declaring it is what keeps the validator from calling the receipt a regression.
# The file it would otherwise trip over is written by the very migration the
# validator exists to audit, so "a new root file the checker does not know about"
# is the one regression this series must not produce while fixing the others.
DATA_ROOT_MARKERS: tuple[str, ...] = (
    # The human-readable record of the layout migration, mirroring the pointer
    # ``scripts/migrate_default_profile.py`` already writes for the root->profiles
    # move. Written by ``hermes_cli.layout_migration.write_layout_receipt`` only when a
    # run actually moved something, and rewritten by each later converging run so it
    # never names a move that did not happen. It is NOT a convergence marker: nothing
    # branches on it, and deleting it costs nothing but the history.
    "MIGRATED_TO_LAYOUT_CONTRACT.md",
)

_MARKERS: dict[str, tuple[str, ...]] = {
    PROFILE: (),
    DATA: DATA_ROOT_MARKERS,
    # No marker on the install root. A marker is a receipt a PERSON reads, and the one receipt
    # this side has -- ``.machine-root-migrated.json``, which the layout migration writes when it
    # has moved something onto the install root -- is machine bookkeeping that the operator never
    # opens and the next converging run rewrites. It is in :data:`UNMANAGED_ENTRIES` below for
    # the same reason it is on the data side: the file is OURS and the layout has nothing to say
    # about where it belongs, and declaring it inert-but-visible would put it in a report bucket
    # that promises a reader.
    INSTALL: (),
}


# Categories a profile home MAY hold as a LINK to one shared tree instead of a tree of its own,
# and where that tree lives when it does. DECLARED, NOT MANAGED: nothing here creates a link,
# repairs one, or resolves one, and no consumer may start doing so on the strength of this table.
#
# The reasoning, which is the operator's: these categories hold only DOWNLOADED ASSETS and no
# per-profile configuration. Five profiles each downloading their own copy of the same language
# servers, or their own copy of the same spritesheet, is five redundant downloads and five places
# for a stale asset to hide -- so the operator points them at one tree per machine, at
# ``<data root>/shared/<category>``, and Windows expresses that as a directory junction per
# profile. It is a statement about where the BYTES are, not a second layout: a reader that opens
# ``<home>/pets/<slug>/`` gets the same bytes either way, and the category stays a category.
#
# Why it is declared rather than created, which is the part a reader must not get wrong: writing a
# link into somebody's home unasked is invasive -- it silently changes what a profile delete, a
# data wipe and an uninstall touch -- and the operator has said more than once that this is not
# theirs to manage. So the contract RECORDS the convention, which is what lets every other reader
# (the validator, the migration, the removal guard) behave correctly around a link, and stops there.
# A category named here is not required to be one. Do not add a writer: if a future feature wants
# to create these links it needs the operator's decision, not this table's silence.
SHARED_CATEGORY_LINKS: dict[str, str] = {
    # The npm staging tree: node_modules plus the linked binaries in bin/, re-downloaded by a
    # recipe, identical for every profile on the machine.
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


# The declared root entries are literal names, but a real home also holds the
# names the FILESYSTEM derives from them: SQLite writes ``state.db-wal`` beside
# its database, a maintenance run writes ``state.db.<kind>.lock``, the updater
# writes a ``.bak`` snapshot beside the file it copied. A table of literal
# entries cannot list any of those, so the validator reported every one of them
# as a violation on a real, healthy home.
#
# WHAT THIS TABLE CANNOT REACH, and why that is not a gap to close. Every row is
# matched against the home ROOT listing -- ``check_home`` does one ``iterdir()`` of
# the home and nothing below it, which is also what keeps it from walking into the
# junctions ``lsp`` and ``pets`` really are. So a derived name that lives INSIDE a
# category is out of its reach by construction, and the concrete case is
# ``state/gateway.loop-tick.<pid>.sock``: one UNIX socket per gateway PID, created and
# unlinked by the running gateway itself, whose whole point is that the ``<pid>`` varies.
# It is not a home-root entry, it needs no row, and adding one would mean teaching the
# validator to descend -- which buys nothing, because a name inside ``state/`` is already
# inside a declared category, and a sub-path rule that could not be checked by the one
# ``iterdir()`` the validator is allowed would be a second, unchecked declaration.
# So: no mechanism is invented for it, and this comment is the record of why.
#
# Order is part of the contract: the table is scanned in order and the first
# match wins, so the ADJACENT sidecar rows come before the ``.lock``/``.bak``
# rows for the same base.
_DERIVED_ENTRIES: dict[str, tuple[DerivedEntry, ...]] = {
    PROFILE: (
        # ADJACENT. SQLite resolves ``-wal``/``-shm``/``-journal`` against the
        # exact database path, so these must stay immediately beside
        # ``state.db`` wherever the base resolves, following the migration's
        # ``adjacent_companions``. These
        # suffixes are spelled the way SQLite appends them to ``state.db``
        # (``state.db-wal``), not with the database's own extension repeated.
        DerivedEntry("state.db", "", "-wal", None),
        DerivedEntry("state.db", "", "-shm", None),
        DerivedEntry("state.db", "", "-journal", None),
        # ADJACENT, and the only non-SQLite row on this side. ``auth.lock`` is
        # ``auth_path.with_suffix(".lock")``, so the name is a function of its base rather than
        # an independent name, and it stays beside its base wherever the base resolves
        # (``auth.json`` now relocates to ``state/``), following the migration's
        # ``adjacent_companions``. Every argument the ``state.db`` sidecars get above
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
    # ``shared-state.db`` -> ``shared/shared-state.db``), so a ``-wal``/``-shm``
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
    # The install root's one derived name, and ADJACENT for the same reason every other ADJACENT
    # row in this table is: the guard is worthless anywhere but beside the thing it guards.
    # ``hermes_cli.install_identity._install_id_file_lock`` opens ``root / ".install_id.lock"``
    # with ``O_CREAT`` and holds ``flock``/``msvcrt.locking`` on it across the read-then-mint
    # window in ``read_or_create_install_id``, which is the window in which two processes
    # starting together would each mint a different identity. Both facts are reasons not to move
    # it: a lock is advisory, so a holder that cannot find it does not fail, it concludes it has
    # exclusive access and proceeds — the guard would report holding while protecting nothing.
    #
    # It is ADJACENT rather than RELOCATABLE because the BASE never moves either. Unlike
    # ``state.db``, ``install_id`` has no ``state/`` to go to on this side: it is declared in
    # place, so a lock relocated to a category would be a lock guarding a file beside it that
    # nothing opens. The row carries ``dot_prefixed`` because the writer spells the name as a
    # literal ``.install_id.lock`` rather than deriving it from the resolved base — see
    # :class:`DerivedEntry` for why that is spelled as a flag on the row rather than as a dot
    # inside ``base``.
    INSTALL: (
        DerivedEntry("install_id", "", ".lock", None, dot_prefixed=True),
    ),
}

# Names that can legitimately sit at a home root without being Hermes's to
# classify. The data root is very often the operator's OWN version-control
# repository, and a validator that calls ``.git`` a violation cries wolf on
# every real machine. ``.machine-root-migrated.json`` is this series' own
# convergence marker: Hermes writes it, but the operator owns the neighbourhood.
UNMANAGED_ENTRIES: dict[str, tuple[str, ...]] = {
    # ``.migrated-from-root.json`` is the root->profiles migration marker, and it is in this
    # table rather than in ``PROFILE_ROOT_ENTRIES`` for the operator's ruling: the file is OUR
    # OWN artefact and the layout does not manage it. It was carrying a row to ``state/`` and
    # the default-profile move's reader reaches it through ``get_hermes_home_path``, which
    # couples a boot-path read to a contract row — and raises ``KeyError`` the moment that
    # row is not there. That is the wrong way round for a marker: its reader must not be
    # able to fail because a table changed. That move is not on this branch, so nothing here
    # creates or reads the marker; the row stays so a home already carrying it is
    # recognised rather than called a regression.
    #
    # The bucket fits, and the difference from the three git names above is the whole point. A
    # git name is the OPERATOR's file that Hermes neither creates nor classifies; this one is
    # Hermes's own file that the layout deliberately declines to manage. Same consequence for the
    # validator — skipped, reported in its own informational bucket, never a failure — reached
    # for the same reason: the file is present in the home, it is ours, and the layout has
    # nothing to say about where it belongs.
    #
    # It was a relocation row for one commit and is this instead from the next, so a home that
    # ran the layout migration already carries a copy at ``state/.migrated-from-root.json``. The
    # ROOT spelling is the one ``scripts/migrate_default_profile.py`` writes and the one its
    # reader honours, so the profile-root copy is what the contract guarantees nothing about.
    PROFILE: (".git", ".gitignore", ".gitattributes", ".migrated-from-root.json"),
    DATA: (".git", ".gitignore", ".gitattributes", ".machine-root-migrated.json"),
    # No git names here, and the reason is that the repository is one level DOWN: the checkout
    # this contract's ``hermes-agent`` category names is the working tree, so its ``.git`` is
    # ``<install root>/hermes-agent/.git`` and never a name at the install root itself. The data
    # and profile rows exist because those roots are very often the operator's own repository;
    # an install root is a directory the installer owns, and the version-control question there
    # is answered one level down where the checkout is.
    #
    # ``.machine-root-migrated.json`` is on all three sides for one reason and not three: it is
    # the convergence marker this series writes, whichever root the migration ran against, and
    # the layout declines to manage it everywhere it appears.
    #
    # ``.pytest_cache`` is a TEST TOOL's directory, not a build output the product ships and not
    # anything the layout creates. There is no ``__pycache__``/``node_modules`` mechanism to
    # reuse here -- the other two roots simply do not carry this problem, because a developer's
    # checkout lives at ``<install root>/hermes-agent`` and running the suite from the install
    # root is not how it is done. It is declared rather than special-cased in the validator
    # because that is the whole discipline of this table: a name that is present, is not ours to
    # judge, and is exempted by being NAMED rather than by a rule that would exempt anything
    # matching it.
    # ``AGENTS.md`` is the operator's own project-memory file, maintained by hand at the
    # install root -- the standing rules the agents working on this installation read.
    # Hermes neither creates nor manages it, so the layout has no opinion about where it
    # belongs and the validator must not report it; it is here so a file that is
    # deliberately present is NAMED rather than merely tolerated.
    INSTALL: (".machine-root-migrated.json", ".pytest_cache", "AGENTS.md"),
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
    # The install root is in NEITHER half of this partition, which the
    # "every declared category lands in exactly one of the two tables" rule above would
    # otherwise forbid -- so read that rule as what it is: a claim about a home that
    # something BOOTSTRAPS.
    #
    # Nothing bootstraps the install root. ``hermes_cli.config.ensure_hermes_home`` and
    # ``hermes_cli.profiles.create_profile`` scaffold the profile side, and the data root's
    # categories are created by whatever profile or subsystem first writes to them; the install
    # root is produced by the installer, which lays down the checkout, the PATH shims, the tool
    # store and the staged payloads in one pass and is not running on a config load. An empty
    # row is the truthful answer to "what does a fresh install root get scaffolded with", and a
    # scaffold here would be the specific defect this partition exists to prevent: a home whose
    # directories are made by nothing, so the first write to one either fails or silently
    # creates a path the contract never promised.
    #
    # Which also means :func:`lazy_categories` is empty here for the same reason and not because
    # the first writer is unknown. Every one of these has a KNOWN first writer -- the installer,
    # or an ``installs/`` payload unpacking into the tree -- and none of them is a caller of this
    # module, so there is nothing for the lazy table to name. The generated contract renders this
    # side's "Fresh home" column from the installer rather than from these two tables.
    INSTALL: (),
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
        # The three in-place categories declared at the bottom of ``PROFILE_CATEGORIES``. LAZY
        # rather than scaffolded because the LAZY table is the one whose contract is "its first
        # writer creates it" -- and for these the honest answer is that the first writer is
        # outside the layout: a plugin that joins the profile, a container subprocess, a curator
        # ledger append. ``hermes_cli.profiles._PROFILE_DIRS`` does scaffold all three at profile
        # CREATE, so both statements are true at once and this row is what says why that is not
        # a contradiction: an empty directory handed to a plugin is not the same as a category
        # the layout promises to pre-create.
        "workspace": "the google_meet plugin's first node registry or meeting write",
        "home": "the first container-backed tool subprocess that needs a HOME to persist under",
        ".curator_backups": "the first skill-ledger append that stores a blob",
        "vault": "the first credential saved (hermes vault add, the Desktop dialog, or a vault-save prompt)",
        "assets": "the first profile avatar set through the desktop/TUI",
    },
    DATA: {
        "runtimes": "a runtime is downloaded by an install the user asked for",
        "models": "model weights are downloaded by an install the user asked for",
        # Same reasoning as the profile-side row: ``backups`` is a destination Hermes COPIES to
        # (``hermes_cli.backup.create_quick_snapshot`` and the prefixed full-archive writer both
        # ``mkdir`` it on first use), so scaffolding an empty recovery directory in every fresh
        # data root would teach an operator to look in a place with nothing in it.
        "backups": "the first full archive or quick snapshot writes it",
        # The desktop app's own root resolution, and it happens BEFORE any plugin is installed:
        # ``apps/desktop/electron/fs-ipc.ts``'s ``desktopPluginsRoot()`` calls ``ensureDir`` on
        # every launch and on every ``hermes:fs:desktopPluginsRoot`` /
        # ``hermes:fs:reconcileDesktopPlugins`` IPC, which is why the directory exists on a data
        # root with no plugins in it at all. Lazy rather than scaffolded for the same reason as
        # the profile side's ``desktop`` row above: a CLI-only install never launches the app, so
        # scaffolding an empty plugin root in every fresh data root would create a directory that
        # most homes' one app-visible subsystem creates for itself anyway.
        "desktop-plugins": "the desktop app resolving its app-level plugin root on launch (fs-ipc.ts desktopPluginsRoot)",
        # Same shape as the rows above: nothing scaffolds it, and a data root that never ran
        # an update or a pm sync has no ``logs/`` at all.
        "logs": "the first update or pm receipt an updater run writes",
    },
    # Empty on purpose; see the ``INSTALL`` row of :data:`_SKELETON_DIRS` for why the install
    # root is outside the scaffolded/lazy partition altogether. Its categories have a first
    # writer (the installer) that is not a caller of this module, so there is nothing here for
    # this table to record.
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
    placements = _ROOT_ENTRIES[side]
    problems: list[str] = []
    owner: dict[str, str] = {}
    for subcategory in _SUBCATEGORIES[side]:
        if not is_category(side, subcategory.parent) or subcategory.name.split("/", 1)[0] != subcategory.parent:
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
        return "category" if is_category(side, parts[0]) else None
    if not is_category(side, parts[0]):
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
    for target in _ROOT_ENTRIES[side].values():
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
        if not is_category(side, parts[0]):
            problems.append(f"{entry.path!r} names {parts[0]!r}, which is not a {side} category")
        if entry.kind not in (DEEP_FILE, DEEP_SUBTREE):
            problems.append(f"{entry.path!r} has unknown kind {entry.kind!r}")
        if "*" in entry.path and (entry.kind != DEEP_SUBTREE or not entry.path.endswith("/*")
                                  or "*" in entry.path[:-2]):
            problems.append(f"{entry.path!r}: only a subtree may use '*', and only as its last segment")
        if entry.kind == DEEP_FILE:
            for name, target in _ROOT_ENTRIES[side].items():
                if target == entry.path:
                    problems.append(f"{entry.path!r} is also the destination of root entry {name!r}")
    return tuple(problems)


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
