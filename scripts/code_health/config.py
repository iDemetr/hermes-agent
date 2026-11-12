"""Targets, file scope and the rule table: the one place a rule's id, scope and fix text live.

A rule's ``fix`` is the text the agent reads at the moment it trips the rule, so it names the
repo-specific remedy rather than restating the rule.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatch

# Master switch, honoured everywhere the ratchet runs (CI, `scripts/check`, the git hooks). It is
# read from main, never from the branch under test, so a PR cannot relax its own check: CI reads
# the merge commit's first parent; local runs read `origin/main` (falling back to the merge-base).
# A flip reaches an open PR on its next CI run (a re-run reuses the old merge commit). "blocking": findings fail;
# "advisory": findings print, the run passes; "off": the ratchet is skipped. Flip it with a
# one-line commit to main; a single rule can instead be demoted with ``blocking=False`` below.
ENFORCEMENT = "blocking"

# Per-unit targets. A unit already over its target keeps its own current value as its cap
# (measured on the base revision) and may only go down; new units must meet the target.
TARGETS = {
    "CC": 20,  # cyclomatic complexity per function (ruff C901 numbers for Python)
    "FUNC_LINES": 300,
    "NESTING": 6,  # nested control-flow blocks inside one function
    "FILE_LINES": 2000,
}

METRIC_FIX = {
    "CC": "split it: extract phases into a topical sibling (`<stem>_<topic>.py`), or replace a"
    " branch ladder with a dict/table -> handler",
    "FUNC_LINES": "extract phases into named helpers or a topical sibling module",
    "NESTING": "return early, or extract the inner block into a helper",
    "FILE_LINES": "offset the growth in the same PR: move an existing function or class into a"
    " topical sibling `<stem>_<topic>.py` (moved code keeps its cap; see root AGENTS.md), or put"
    " new tests in a new `test_<stem>_<topic>.py`; new behaviour never goes into a facade",
    "MEASURE": "the file must parse and measure (a file that cannot be measured cannot be"
    " judged); fix the syntax, or report the measurer bug",
}

PY_EXCLUDE = ("website/*", "*/node_modules/*", "node_modules/*")
TS_EXCLUDE = PY_EXCLUDE + ("*.d.ts", "*/dist/*", "*/build/*", "*/generated/*", "*.generated.ts")
TESTS = ("tests/*", "*/tests/*", "tests-js/*", "*/conftest.py")
# One-shot processes that serve a single profile (CI/release scripts, skill scripts run as a
# child with a scoped env, installers): the profile-scope rules don't apply to them.
SINGLE_PROFILE = TESTS + ("scripts/*", "skills/*", "optional-skills/*", "evals/*", "setup.py")

# Files that still join a relocatable home entry onto a home. HX014 is silent on them; every
# entry must have at least one real site (asserted by tests/scripts/test_hx014_home_layout.py),
# so the list can only shrink: remove the file when its last site is fixed. EMPTY: every real
# site is fixed and every correct one carries its own `# health: allow HX014 -- <why>`.
_HOME_LAYOUT_BURN_DOWN = ()
# Files that still spell a profile CATEGORY (``home / "logs"``) or carry a `get_hermes_dir` pair
# the contract does not declare. HX015 is silent on them; every entry must have a real site
# (tests/scripts/test_hx015_category_join.py), so the list can only shrink. TD-24 owns the sweep;
# this card introduced the seam and the gate.
_CATEGORY_BURN_DOWN = (
    'agent/agent_init.py',
    'agent/coding_context.py',
    'agent/curator.py',
    'agent/curator_backup.py',
    'agent/learning_graph.py',
    'agent/learning_mutations.py',
    'agent/lsp/install.py',
    'agent/pet/store.py',
    'agent/provider_media.py',
    'agent/skill_utils.py',
    'agent/ssl_verify.py',
    'agent/system_prompt.py',
    'agent/vault_store.py',
    'cron/jobs.py',
    'cron/lifecycle_guard.py',
    'cron/scheduler.py',
    'cron/scheduler_authority.py',
    'cron/store_health.py',
    'gateway/channel_directory.py',
    'gateway/config.py',
    'gateway/hooks.py',
    'gateway/mirror.py',
    'gateway/pairing.py',
    'gateway/platforms/api_server.py',
    'gateway/platforms/webhook_filters.py',
    'gateway/platforms/whatsapp_common.py',
    'gateway/run.py',
    'gateway/run_idle_exit.py',
    'gateway/session_group_controls.py',
    'gateway/session_managed_worker_log.py',
    'gateway/session_prune.py',
    'hermes_cli/active_sessions.py',
    'hermes_cli/agent_import.py',
    'hermes_cli/agent_plugins.py',
    'hermes_cli/backup_sqlite.py',
    'hermes_cli/claw.py',
    'hermes_cli/cli_session_mixin.py',
    'hermes_cli/cli_tui_runtime_mixin.py',
    'hermes_cli/config.py',
    'hermes_cli/config_home.py',
    'hermes_cli/config_migrations.py',
    'hermes_cli/container_boot.py',
    'hermes_cli/dashboard_auth/audit.py',
    'hermes_cli/data_cleanup.py',
    'hermes_cli/data_cleanup_holders.py',
    'hermes_cli/debug.py',
    'hermes_cli/doctor_state.py',
    'hermes_cli/dump.py',
    'hermes_cli/gateway_launchd.py',
    'hermes_cli/gateway_runtime_start.py',
    'hermes_cli/gateway_windows.py',
    'hermes_cli/left_core_migration.py',
    'hermes_cli/logs.py',
    'hermes_cli/main.py',
    'hermes_cli/main_agent_cmds.py',
    'hermes_cli/main_dashboard.py',
    'hermes_cli/memory_provider_migration.py',
    'hermes_cli/observability/shared_metrics_catalog.py',
    'hermes_cli/observability/shared_metrics_snapshot.py',
    'hermes_cli/plugin_catalog.py',
    'hermes_cli/plugin_dev.py',
    'hermes_cli/plugin_host_profiles.py',
    'hermes_cli/plugin_provider_requests.py',
    'hermes_cli/plugins_cmd.py',
    'hermes_cli/plugins_cmd_git.py',
    'hermes_cli/plugins_cmd_remove.py',
    'hermes_cli/plugins_discovery.py',
    'hermes_cli/profile_describer.py',
    'hermes_cli/profiles.py',
    'hermes_cli/security_advisories.py',
    'hermes_cli/security_audit.py',
    'hermes_cli/sessions_cmd.py',
    'hermes_cli/sessions_cmd_browse.py',
    'hermes_cli/sessions_repair_profiles.py',
    'hermes_cli/skin_cmd.py',
    'hermes_cli/skin_engine.py',
    'hermes_cli/status.py',
    'hermes_cli/update_receipt.py',
    'hermes_cli/web_routers/cron.py',
    'hermes_cli/web_routers/files.py',
    'hermes_cli/web_routers/ops.py',
    'hermes_cli/web_routers/profiles.py',
    'hermes_cli/web_routers/sessions.py',
    'hermes_cli/web_routers/status.py',
    'hermes_cli/web_server_cron.py',
    'hermes_cli/web_server_dashboard.py',
    'hermes_cli/web_server_gateway.py',
    'hermes_cli/web_server_plugin_profiles.py',
    'hermes_cli/web_server_profiles.py',
    'hermes_cli/welcome_trial.py',
    'hermes_cli/worktree_ops.py',
    'hermes_constants_scratch.py',
    'hermes_home_layout_check.py',
    'hermes_home_layout_safety.py',
    'hermes_logging.py',
    'hermes_state.py',
    'hermes_state_guard.py',
    'hermes_state_schema.py',
    'plugins/google_meet/cli.py',
    'plugins/google_meet/node/registry.py',
    'plugins/google_meet/node/server.py',
    'plugins/google_meet/process_manager.py',
    'plugins/hermes-achievements/dashboard/plugin_api.py',
    'plugins/platforms/photon/adapter.py',
    'plugins/platforms/telegram/adapter.py',
    'plugins/plugin_loader.py',
    'pm/plugins_state.py',
    'providers/__init__.py',
    'tools/approval_floors.py',
    'tools/bot_live_delivery.py',
    'tools/browser_harness_dirs.py',
    'tools/browser_use_cli.py',
    'tools/connectors/portal/tools_cache.py',
    'tools/credential_files.py',
    'tools/cronjob_job_args.py',
    'tools/debug_helpers.py',
    'tools/delegate_tool_child_run.py',
    'tools/discord_tool.py',
    'tools/environments/base_output.py',
    'tools/mcp_schema_cache.py',
    'tools/mcp_tool_config.py',
    'tools/memory_tool.py',
    'tools/osv_check.py',
    'tools/process_registry_output_log.py',
    'tools/process_registry_results.py',
    'tools/skill_ledger.py',
    'tools/skill_manager_tool.py',
    'tools/skill_usage.py',
    'tools/skills_tool.py',
    'tools/transcription_whisper_cpp.py',
    'tools/wake_word_engines.py',
    'tools/write_approval.py',
    'tools/xai_http.py',
    'tui_gateway/change_watcher.py',
    'tui_gateway/host_supervisor.py',
    'tui_gateway/methods_profiles.py',
    'tui_gateway/methods_session.py',
    'tui_gateway/server.py',
    'tui_gateway/session_workdir.py',
    'tui_gateway/turn_marker.py',
    'ui-tui/scripts/native_canonical_probe.py',
)
@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    fix: str
    source: str  # "ruff" | "ast" | "regex"
    exclude: tuple[str, ...] = TESTS
    blocking: bool = True
    include: tuple[str, ...] = ()  # when set, the rule applies only to these paths
    pattern_id: str = ""  # regex rules: id in scripts/ci/profile_scope_patterns.json


# Heuristic rules print as warnings until a frozen replay (`python -m scripts.code_health.replay`)
# shows most of their hits on merged PRs are real problems; flip a rule to blocking with that
# evidence in the PR. Reviewers' samples put these between ~12% and ~60% precision.
WARN_UNTIL_REPLAYED = False

RULES: tuple[Rule, ...] = (
    # Swallowed exceptions: the top statically-catchable bug cause in the fix sample.
    Rule("S110", "try/except/pass", "log it or narrow the except; a silent pass hides the"
         " failure the next bug report is about", "ruff"),
    # ruff (pinned, --ignore-noqa) passes a handler that re-raises or logs the traceback; a
    # message-only log such as `logger.warning("...: %s", e)` still counts as swallowed.
    Rule("BLE001", "blind `except Exception`", "catch the exceptions this code can actually"
         " raise; a deliberate catch-all boundary must re-raise or log the traceback"
         " (`logger.exception(...)` or `exc_info=True`; `logger.warning(..., e)` is not enough)."
         " `# noqa` is ignored here: waive with `# health: allow BLE001 -- <why>`", "ruff"),
    Rule("E722", "bare `except:`", "catch a named exception (bare except also swallows"
         " KeyboardInterrupt/SystemExit)", "ruff"),
    # Correctness basics.
    # tui_gateway method modules get the server's names injected (`bind_module(globals(), ...)`).
    Rule("F821", "undefined name", "import or define it", "ruff", exclude=("tui_gateway/*",)),
    Rule("F823", "local used before assignment", "assign before use or declare global",
         "ruff", exclude=()),
    Rule("F811", "redefinition of unused name", "remove the shadowed definition", "ruff",
         exclude=()),
    Rule("F841", "unused local variable", "delete it or use it", "ruff", exclude=()),
    Rule("RUF006", "dangling asyncio task", "keep a reference to the task (it can be garbage"
         " collected mid-run) and handle its exception", "ruff"),
    # Hangs.
    Rule("ASYNC230", "blocking open() in async def", "`await asyncio.to_thread(...)`", "ruff"),
    Rule("ASYNC240", "blocking path call in async def", "`await asyncio.to_thread(...)`",
         "ruff"),
    Rule("S113", "HTTP request without timeout", "pass `timeout=`", "ruff"),
    Rule("HX006", "subprocess/urlopen without timeout", "pass `timeout=`; an asyncio"
         " `proc.communicate()` goes inside `asyncio.wait_for(..., timeout=...)` (a child or"
         " socket that never answers hangs forever); after `proc.kill()` reap with `proc.wait()`,"
         " never a bare `communicate()` (it blocks while a grandchild holds the pipe)", "ast"),
    Rule("HX007", "sync config I/O inside async def", "`await asyncio.to_thread(load_config)`"
         " or read it before entering the event loop", "ast"),
    Rule("HX008", "asyncio.get_event_loop()", "`asyncio.get_running_loop()` inside a"
         " coroutine; `asyncio.run()` at an entry point", "ast"),
    Rule("HX009", "isinstance(r, Exception) on gather results", "check `BaseException`:"
         " `gather(return_exceptions=True)` also returns CancelledError", "ast"),
    # Profile scope (one process serves many profiles).
    Rule("HX001", "hardcoded Hermes home", "`get_hermes_home()` for paths,"
         " `display_hermes_home()` for user-facing text (`hermes_constants`); a path that"
         " deliberately lives under the user's home, not the profile (e.g. the profiles root),"
         " takes `# health: allow HX001 -- <why>`", "ast",
         blocking=WARN_UNTIL_REPLAYED,
         exclude=SINGLE_PROFILE + ("hermes_constants.py",)),
    # The contract relocates the name (its destination differs from the name), so joining it
    # onto a home root reads the path the migration left behind.
    Rule("HX014", "relocatable home entry joined onto a home",
         "`get_hermes_home_path(\"<name>\", category=\"<cat>\", home=...)`"
         " (`hermes_constants`): the contract relocates this name -- its destination differs"
         " from the name -- while `home / \"<name>\"` stays the home-root path the rest of the"
         " process no longer reads. EXCEPTION (D11): a store that has its own ladder takes it,"
         " never this resolver -- `state.db` -> `hermes_state.default_db_path_for(home)`,"
         " `auth.json` -> `hermes_cli.auth.auth_store_path_for(home)` / `_auth_file_path()`,"
         " `.env` -> `hermes_constants.default_env_path_for(home)` / `get_env_path()`. The"
         " generic resolver prefers a populated root copy; for these three that splits the"
         " reader from the writer (the CLI opens the stale store while the gateway writes"
         " `state/`), and for the spool it loses queued messages. DEPTH 2 (TD-13): a"
         " `<home>/<category>/<name>` join (or a `get_hermes_home_path(...)`/`get_hermes_dir(...)`"
         " + segment) must be a declared second-level name -- `get_hermes_deep_path(\"<cat>/<name>\")`"
         " for a file a reader resolves, or a declared subtree/container for a directory its owner"
         " generates (`hermes_home_layout_deep._DEEP_ENTRIES`); inventing `<category>/<anything>/` is"
         " what the arm flags", "ast",
         exclude=SINGLE_PROFILE + ("hermes_constants.py",) + _HOME_LAYOUT_BURN_DOWN),
    Rule("HX015", "profile category joined by hand", "`get_hermes_category_path(\"<name>\")`"
         " (`hermes_constants`): a first-level directory of the profile home is a contract row,"
         " not a literal. A hand-written `home / \"logs\"` works until the category moves, and"
         " then the move is a sweep of every reader -- the failure HX014 fixed one level down."
         " A directory grouping inside a category takes `get_hermes_subcategory_path(\"<a>/<b>\")`."
         " The `get_hermes_dir(old, new)` pair likewise comes from"
         " `hermes_home_layout.LEGACY_ALIASES`, never from two call-site strings: a pair the table"
         " does not hold raises at runtime and is reported here.", "ast",
         exclude=SINGLE_PROFILE + ("hermes_constants.py",) + _CATEGORY_BURN_DOWN),
    Rule("HX002", "new HERMES_* environment variable", "behavioural settings go in"
         " config.yaml, secrets through the secret scope; `.env` is for credentials only",
         "ast", exclude=SINGLE_PROFILE),
    Rule("HX004", "UnscopedSecretError falls back to os.getenv", "bind the owning profile's"
         " secret scope at the spawn site; never read the launch profile's environment",
         "ast", exclude=SINGLE_PROFILE),
    Rule("HX005", "home/config/env captured at import time", "resolve it at call time"
         " (`get_hermes_home()`, `load_config()`) or key the slot by `hermes_home_key()`;"
         " module constants hold the launch profile's value", "ast",
         exclude=SINGLE_PROFILE),
    Rule("HX012", "raw threading.Thread", "`spawn_context_thread(...)` so the thread keeps"
         " the caller's profile scope (ContextVars do not cross a bare Thread)", "ast",
         blocking=WARN_UNTIL_REPLAYED,
         exclude=SINGLE_PROFILE),
    Rule("PS-P05", "child env built from os.environ", "`served_profile_child_env()`; the"
         " child otherwise inherits the launch profile's home and secrets", "regex",
         exclude=SINGLE_PROFILE, blocking=WARN_UNTIL_REPLAYED, pattern_id="P05"),
    Rule("PS-P06", "raw platform credential getenv", "read it through the profile's secret"
         " scope (`get_secret`)", "regex", exclude=SINGLE_PROFILE,
         blocking=WARN_UNTIL_REPLAYED, pattern_id="P06"),
    # Process identity.
    Rule("HX003", "process identity from argv substrings", "use"
         " `gateway.status.looks_like_gateway_command_line` /"
         " `hermes_cli.update_cmd._hermes_holder_subcommand` and match full cmdlines", "ast",
         blocking=WARN_UNTIL_REPLAYED),
    # Config truthiness.
    Rule("HX010", "bool() of a config/env string", "`bool(\"false\")` is True. Is it set?"
         " `os.getenv(\"X\") is not None` (or `!= \"\"` to treat empty as unset). A boolean"
         " flag? `is_truthy_value(...)`, which is False for any non-flag string such as a key",
         "ast", blocking=WARN_UNTIL_REPLAYED),
    # Structure.
    Rule("HX011", "if/elif ladder on one name", "use a dict/table -> handler (`_SLASH_DISPATCH`"
         " is the shape)", "ast", exclude=()),
    # Tests: a fixed delay is a race against the runner's load (the usual flake).
    Rule("HX013", "wall-clock sleep in a test", "wait for the condition, not the clock: an"
         " Event the code under test sets (`threading.Event` / `asyncio.Event`, `.wait(timeout=)`),"
         " or poll with `tests.waiting.wait_until(predicate, timeout=...)` (`async_wait_until` in a"
         " coroutine; a poll loop's interval under a deadline or a `range(n)` bound passes); a stand-in that must hang"
         " blocks on an Event the test sets at teardown."
         " `sleep(0)` to yield is fine. A delay that IS the behaviour under test takes"
         " `# health: allow HX013 -- <why>`", "ast", include=TESTS, exclude=()),
)

RULES_BY_ID = {rule.id: rule for rule in RULES}
RUFF_CODES = tuple(rule.id for rule in RULES if rule.source == "ruff")
ALLOW_SYNTAX = "# health: allow <RULE> -- <why>"


def _matches(path: str, globs: tuple[str, ...]) -> bool:
    return any(fnmatch(path, glob) for glob in globs)


def rule_applies(rule: Rule, path: str) -> bool:
    if rule.include and not _matches(path, rule.include):
        return False
    return not _matches(path, rule.exclude)


def in_scope(path: str) -> str | None:
    """Language of a tracked path the engine measures, or None."""
    if path.endswith(".py"):
        return None if _matches(path, PY_EXCLUDE) else "py"
    if path.endswith((".ts", ".tsx", ".mts", ".cts")):
        return None if _matches(path, TS_EXCLUDE) else "ts"
    return None
