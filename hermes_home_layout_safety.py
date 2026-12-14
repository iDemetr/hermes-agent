"""What a layout collision may do, decided by WHAT the colliding thing is.

The merge rule in ``hermes_cli.layout_migration`` is path-shaped: a file by
modification time, a directory as a unit, a lock destination-wins. That is right
for a regenerated model catalog and wrong for a credential, a live database and a
directory of user content, so this module answers a different question: not "how
do two files combine" but "may these two combine at all". The rules are the
approved Layout Migration Policy v1
(``.agents/skills/hermes-safe-update/references/layout-migration-policy.md``).

Every decision is a pure function of the two paths -- nothing here writes -- and
every class is read from the layout contract (``hermes_home_layout``), never from
a hand-written list. An answer is a stable reason string, so a report is readable
by a person and greppable by a script.

It does not reconcile: a collision it cannot prove safe is a BLOCK that leaves
both sides in place, resolved through the guard's plan/approve flow.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import hermes_home_layout as layout
from hermes_constants import get_hermes_category_path

# ---------------------------------------------------------------------------
# Classes
# ---------------------------------------------------------------------------

#: Credentials. Never merged, never overwritten: the canonical copy is the only copy.
SECRETS = "secrets"

#: A file whose content IS the identity of the home or profile; pinned, so never relocated.
IDENTITY = "identity"

#: Declarative configuration: a wholesale rewrite loses the user's comments and ordering.
CONFIG = "config"

#: A SQLite database; the base and its sidecars are one thing (:func:`decide_database_unit`).
DB_UNIT = "db-unit"

#: A directory holding user content. Never deleted to make a migration pass.
USER_DIR = "user-dir"

#: A JSON file under ``state/``: machine-written, but a record, not a regenerable cache.
STATE_JSON = "state-json"

#: Reproducible from nothing; two copies are interchangeable, so the destination may win.
REGENERABLE = "regenerable"

#: A holder record, lock or heartbeat: replacing it under a live holder breaks the exclusion.
LOCK = "lock"

#: Not covered by an explicit rule. Policy v1: an unknown collision is a conflict, not a copy.
UNKNOWN = "unknown"

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

#: The destination does not exist -- move the source as a unit.
MOVE = "move"

#: The existing merge rule for this kind of entry applies.
MERGE = "merge"

#: The destination's copy is authoritative; the source copy is dropped.
DESTINATION_WINS = "destination-wins"

#: The two sides hold the same bytes; the source copy is dropped.
IDENTICAL = "identical"

#: Neither side may be touched; the source stays and the reason is reported.
BLOCK = "block"

# ---------------------------------------------------------------------------
# Reasons -- the stable half of a report line
# ---------------------------------------------------------------------------

R_MOVE = "destination-absent"
R_REGENERABLE = "regenerable"
R_LOCK = "lock"
R_IDENTICAL = "identical"
R_STUB_SOURCE = "stub-source"
R_STUB_DESTINATION = "stub-destination"
R_REAL_REAL = "real-real"
R_EMPTY_DESTINATION = "empty-destination"
R_EMPTY_SOURCE = "empty-source"
R_NON_EMPTY_DIRECTORY = "non-empty-directory"
R_MANIFEST = "directory-manifest-differs"
R_TOO_LARGE = "directory-too-large-to-verify"
R_DATABASE_UNIT = "database-unit-differs"
R_KIND_MISMATCH = "kind-mismatch"
R_UNCLASSIFIED = "unclassified"

#: The prefix every refusal carries, so a script can tell a protected refusal from
#: a locked file.
BLOCK_PREFIX = "protected"

# Credentials are recognised by name because the contract declares PLACEMENT, not
# secret-ness -- narrowly, since a false positive blocks a regenerable cache.
_SECRET_NAMES = frozenset({".env", "auth.json"})
_SECRET_HINTS = ("token", "secret", "credential")

#: Holder records the contract places as loose files; same class as a ``*.lock``.
_LOCK_NAMES = frozenset(
    {"gateway_state.json", "gateway.heartbeat", "gateway.lifecycle.json", "processes.json"}
)

#: ``pending_messages`` (underscore) is the legacy user spool; ``pending-messages/``
#: (hyphen) is the live gateway buffer. Different things: this one is user content.
_LEGACY_USER_DIRS = frozenset({"pending_messages"})

#: SQLite resolves a sidecar against the EXACT database path, so a sidecar is part of
#: the database, not a file of its own.
_SQLITE_SIDECARS = ("-wal", "-shm", "-journal")

#: Policy v1: compare full manifests if small, otherwise keep both and block. This is
#: where "small" stops.
MAX_MANIFEST_FILES = 500
MAX_MANIFEST_BYTES = 32 * 1024 * 1024

#: A read block: a large file is hashed in a few reads, a 25 KiB secret in one.
_HASH_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Decision:
    """One collision's verdict: ``action`` is what the mover may do, ``reason``/``detail`` why."""

    action: str
    reason: str = ""
    detail: str = ""

    @property
    def blocked(self) -> bool:
        return self.action == BLOCK

# ---------------------------------------------------------------------------
# Content helpers -- all read-only
# ---------------------------------------------------------------------------


def sha256_of(path: Path) -> str | None:
    """The SHA-256 of *path*, or None when it cannot be read."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            while True:
                block = stream.read(_HASH_CHUNK)
                if not block:
                    break
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def same_content(left: Path, right: Path) -> bool:
    """Whether two files hold the same bytes.

    Size first, then the hash: a file that changed size cannot have kept its content.
    """
    try:
        if left.stat().st_size != right.stat().st_size:
            return False
    except OSError:
        return False
    left_hash, right_hash = sha256_of(left), sha256_of(right)
    if left_hash is None or right_hash is None:
        return False
    return left_hash == right_hash


def env_key_count(path: Path) -> int:
    """How many real ``KEY=value`` pairs *path* holds; a key with an empty value does not count."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    count = 0
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() and value.strip():
            count += 1
    return count


def _json_is_empty(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return False
    return data in ({}, [], None, "")


def _yaml_is_empty(path: Path) -> bool:
    """Whether a YAML file holds nothing but comments and whitespace.

    Not a parse: a line that is not a comment and not blank is a conservative answer to
    "does this file carry a value the user wrote", and a parse would need a dependency.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return False
    return True


def _sqlite_is_empty(path: Path) -> bool:
    """Whether a SQLite database holds no rows in any user table.

    Opened ``immutable=1`` so the check cannot write, cannot create a WAL and cannot take a
    lock the live owner wants. A database that cannot be opened is not a stub.
    """
    try:
        uri = f"file:{path.as_posix()}?mode=ro&immutable=1"
        with sqlite3.connect(uri, uri=True) as connection:
            tables = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            for (name,) in tables:
                if name.startswith("sqlite_"):
                    continue
                count = connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                if count:
                    return False
    except sqlite3.Error:
        return False
    return True


def is_stub(path: Path) -> bool:
    """Whether *path* is a generated shell rather than content.

    A stub, per policy v1: 0 bytes, an empty JSON/YAML document, an empty directory, a
    keyless ``.env`` or a SQLite database with no rows.
    """
    try:
        if path.is_dir() and not path.is_symlink():
            return not any(path.iterdir())
        if path.stat().st_size == 0:
            return True
    except OSError:
        return False
    suffix = path.suffix.lower()
    if path.name == ".env" or suffix == ".env":
        # A dot-file has no suffix in pathlib, and ``.env`` is THE dot-file here.
        return env_key_count(path) == 0
    if suffix == ".json":
        return _json_is_empty(path)
    if suffix in (".yaml", ".yml"):
        return _yaml_is_empty(path)
    if suffix == ".db":
        return _sqlite_is_empty(path)
    return False


def _has_entries(path: Path) -> bool:
    try:
        return any(path.iterdir())
    except OSError:
        return False


def directory_manifest(
    path: Path,
    *,
    max_files: int = MAX_MANIFEST_FILES,
    max_bytes: int = MAX_MANIFEST_BYTES,
) -> dict[str, str] | None:
    """``relative name -> sha256`` for every file under *path*, or None when too large.

    None is the caller's signal to BLOCK rather than to guess. Links are not followed: a
    category may be a junction into a shared tree, and hashing that would make the verdict
    about somebody else's data.
    """
    manifest: dict[str, str] = {}
    total = 0
    for root, dirs, names in os.walk(path, followlinks=False):
        dirs[:] = [name for name in dirs if not _is_link(Path(root) / name)]
        for name in sorted(names):
            child = Path(root) / name
            if child.is_symlink() or not child.is_file():
                continue
            try:
                size = child.stat().st_size
            except OSError:
                return None
            total += size
            if len(manifest) >= max_files or total > max_bytes:
                return None
            digest = sha256_of(child)
            if digest is None:
                return None
            manifest[child.relative_to(path).as_posix()] = digest
    return manifest


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
    except OSError:
        return True
    return False

# ---------------------------------------------------------------------------
# Classification -- read off the contract
# ---------------------------------------------------------------------------


def _category_disposable(side: str, category: str | None) -> bool | None:
    """Whether *category* is declared regenerable, or None when it is unknown."""
    if category is None:
        return None
    for declared in layout.categories(side):
        if declared.name == category:
            return declared.disposable
    return None


def _contract_target(side: str, name: str) -> str | None:
    """The path the contract puts the home-root entry *name* at, or None."""
    resolved = layout.classify(side, name)
    if resolved is None:
        return None
    target = resolved[1]
    return target if target != name else None


def _target_category(side: str, name: str) -> str | None:
    if layout.is_category(side, name):
        return name
    target = _contract_target(side, name)
    if not target:
        return None
    return target.split("/", 1)[0]


def _enclosing_category(home: Path, path: Path) -> str | None:
    """The category *path* sits in, when it sits in one."""
    try:
        parts = path.relative_to(home).parts
    except ValueError:
        return None
    return parts[0] if len(parts) > 1 else None


def _looks_secret(name: str) -> bool:
    lowered = name.lower()
    if not lowered.endswith((".json", ".yaml", ".yml")):
        return False
    return any(hint in lowered for hint in _SECRET_HINTS)


def classify(home: Path, side: str, path: Path) -> str:
    """The class of *path*, for a home *side* rooted at *home*.

    Name-shaped facts first (a credential, a database, a lock), because they say what the
    thing IS. Then the contract, which says where it LIVES: a home-root entry is judged by
    the category its row puts it in, a path inside a category by that category. A category
    the contract declares disposable is regenerable; one it does not is user content.
    """
    name = path.name
    if name in _SECRET_NAMES or _looks_secret(name):
        return SECRETS
    if name == "config.yaml":
        # Declared before the identity check on purpose: the contract pins ``config.yaml``
        # as an identity file, policy v1 classes it as CONFIG.
        return CONFIG
    if name in layout.identity_files(side):
        return IDENTITY
    if name.endswith(".db"):
        return DB_UNIT
    if name.endswith((".lock", ".pid")) or name in _LOCK_NAMES:
        return LOCK

    try:
        relative = path.relative_to(home)
    except ValueError:
        return UNKNOWN
    at_home_root = len(relative.parts) == 1
    category = (
        _target_category(side, name) if at_home_root else _enclosing_category(home, path)
    )
    disposable = _category_disposable(side, category)

    if path.is_dir() and not path.is_symlink():
        if name in _LEGACY_USER_DIRS:
            return USER_DIR
        if disposable is True:
            return REGENERABLE
        if disposable is False:
            return USER_DIR
        return UNKNOWN

    if disposable is True:
        return REGENERABLE
    if name.endswith((".json", ".jsonl")):
        return STATE_JSON
    if name.endswith((".yaml", ".yml")):
        return CONFIG
    if name.endswith(".log"):
        return REGENERABLE
    return UNKNOWN

# ---------------------------------------------------------------------------
# The decisions
# ---------------------------------------------------------------------------


def decide_database_unit(src_base: Path, dst_base: Path) -> Decision:
    """Whether a database and its sidecars may be reconciled.

    The base and its ``-wal``/``-shm``/``-journal`` sidecars are one thing: a base replaced
    while its WAL stays behind is a corrupted database, and a base merged with another
    copy's WAL is worse. The comparison is over the WHOLE unit, and any difference -- a
    missing sidecar, an extra one, a byte that differs -- is a block.
    """
    src_unit = database_unit(src_base)
    dst_unit = database_unit(dst_base)
    if not dst_unit:
        return Decision(MOVE, R_MOVE, "the destination unit is absent")
    src_names = sorted(item.name for item in src_unit)
    dst_names = sorted(item.name for item in dst_unit)
    if src_names != dst_names:
        return Decision(
            BLOCK,
            R_DATABASE_UNIT,
            f"the units hold different files: source {src_names}, destination {dst_names}",
        )
    for left, right in zip(sorted(src_unit), sorted(dst_unit)):
        if not same_content(left, right):
            return Decision(
                BLOCK, R_DATABASE_UNIT, f"{left.name} differs from the destination's copy"
            )
    return Decision(IDENTICAL, R_IDENTICAL, "the two units hold the same bytes")


def database_unit(base: Path) -> tuple[Path, ...]:
    """The base and every SQLite sidecar that belongs to it.

    A sidecar is collected whether or not the base is there: a destination holding a WAL
    and no base is an orphan, and its unit is still the thing that must not be merged into.
    """
    unit: list[Path] = []
    if base.exists():
        unit.append(base)
    for suffix in _SQLITE_SIDECARS:
        sidecar = base.with_name(base.name + suffix)
        if sidecar.exists():
            unit.append(sidecar)
    return tuple(unit)


def decide_collision(home: Path, side: str, src: Path, dst: Path) -> Decision:
    """What may happen to *src* when *dst* already exists, in the home *side*.

    The module-level half of :class:`CollisionPolicy`: the policy object holds the home and
    the side, this function holds the rules.
    """
    policy = CollisionPolicy(home=home, side=side)
    if not (dst.exists() or dst.is_symlink()):
        return Decision(MOVE, R_MOVE, "the destination does not exist")
    source_is_dir = src.is_dir() and not src.is_symlink()
    destination_is_dir = dst.is_dir() and not dst.is_symlink()
    if source_is_dir != destination_is_dir:
        return Decision(
            BLOCK,
            R_KIND_MISMATCH,
            "the source and the destination are different kinds of thing",
        )
    if source_is_dir:
        return policy._decide_directory(src, dst)
    return policy._decide_file(src, dst)


@dataclass(frozen=True)
class CollisionPolicy:
    """The rules for one home, applied to the collisions inside it.

    A value, not a module of functions, so the mover can hold one and the tests can build
    one over a temporary home.
    """

    home: Path
    side: str

    def classify(self, path: Path) -> str:
        return classify(self.home, self.side, path)

    def decide(self, src: Path, dst: Path) -> Decision:
        """What may happen to *src* when *dst* already exists."""
        return decide_collision(self.home, self.side, src, dst)

    def _decide_file(self, src: Path, dst: Path) -> Decision:
        cls = self.classify(src)
        if cls == LOCK:
            return Decision(
                DESTINATION_WINS,
                R_LOCK,
                "a holder record means nothing once its holder is gone",
            )
        if cls == REGENERABLE:
            return Decision(MERGE, R_REGENERABLE, "both copies are regenerable")
        if same_content(src, dst):
            return Decision(IDENTICAL, R_IDENTICAL, "the two files hold the same bytes")
        if is_stub(src):
            return Decision(
                BLOCK,
                R_STUB_SOURCE,
                "the source is a generated stub and the destination is real",
            )
        if is_stub(dst):
            return Decision(
                BLOCK,
                R_STUB_DESTINATION,
                "the destination is a stub; restoring the source needs approval",
            )
        return Decision(BLOCK, R_REAL_REAL, "both sides are real and they differ")

    def _decide_directory(self, src: Path, dst: Path) -> Decision:
        cls = self.classify(src)
        if not _has_entries(dst):
            return Decision(
                MERGE, R_EMPTY_DESTINATION, "the destination is empty; the source moves in"
            )
        if not _has_entries(src):
            return Decision(
                DESTINATION_WINS, R_EMPTY_SOURCE, "the source holds nothing to lose"
            )
        if cls == REGENERABLE:
            return Decision(DESTINATION_WINS, R_REGENERABLE, "both copies are regenerable")
        source_manifest = directory_manifest(src)
        destination_manifest = directory_manifest(dst)
        if source_manifest is None or destination_manifest is None:
            return Decision(
                BLOCK,
                R_TOO_LARGE,
                "the trees are too large to verify, so they are not reconciled",
            )
        if source_manifest == destination_manifest:
            return Decision(IDENTICAL, R_IDENTICAL, "the two trees hold the same files")
        return Decision(
            BLOCK,
            R_NON_EMPTY_DIRECTORY if cls == USER_DIR else R_UNCLASSIFIED,
            "the destination is not empty and the two trees differ",
        )

    def conflict_text(self, src: Path, dst: Path, decision: Decision) -> str:
        """The report line for a refusal: one line, both paths, the stable reason, the detail.

        It is the only thing a reader gets to go on, so it says what was refused and why.
        """
        detail = f": {decision.detail}" if decision.detail else ""
        return f"{src} (protected: {decision.reason}{detail}; destination {dst})"

# ---------------------------------------------------------------------------
# The journal
# ---------------------------------------------------------------------------

#: Where the refusals are recorded: the home's own ``logs`` category, the declared place
#: for what a run did.
CONFLICT_JOURNAL_NAME = "layout-conflicts.json"


def write_conflict_journal(home: Path, entries: list[str]) -> bool:
    """Record the blocked collisions under the home's ``logs`` category.

    Names paths and reasons, nothing else; written atomically. Never raises, because a
    layout repair must not fail a CLI start -- it reports whether it landed.
    """
    if not entries:
        return False
    logs = get_hermes_category_path("logs", home=home)
    payload = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "home": str(home),
        "conflicts": sorted(entries),
    }
    try:
        logs.mkdir(parents=True, exist_ok=True)
        handle, tmp_name = tempfile.mkstemp(dir=logs, prefix=".layout-conflicts.", suffix=".tmp")
    except OSError:
        return False
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, logs / CONFLICT_JOURNAL_NAME)
    except OSError:
        return False
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    return True
