"""Service-manager operations for an explicit canonical profile.

The legacy start helpers refresh units, regenerate plists, or fall back to
unmanaged processes. Client startup must not call those helpers. An existing
registration is verified; a disabled or moved registration may be repaired in
place, but a service is never created where none exists.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
import hashlib
import io
import logging
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import time
from xml.parsers.expat import ExpatError

from gateway.runtime_contract import RuntimeState
from hermes_cli._subprocess_compat import windows_hide_flags

logger = logging.getLogger(__name__)


class RuntimeStartError(RuntimeError):
    def __init__(self, reason: str, state: RuntimeState = "inaccessible"):
        super().__init__(reason)
        self.reason, self.state = reason, state


def remaining(deadline: float) -> float:
    budget = deadline - time.monotonic()
    if budget <= 0:
        raise TimeoutError
    return budget


def service_suffix(home: Path) -> str:
    """Host-service suffix for the REQUESTED home, never the initiating client's env.

    Same rule as ``hermes_cli.gateway._profile_suffix``: only the platform-native
    default home owns the bare unit name; ``<root>/profiles/<name>`` yields the
    profile name; any other root (Docker, a temp harness) yields a path hash so a
    custom root can never resolve to the production ``hermes-gateway`` unit.
    """
    from hermes_constants import _get_platform_default_hermes_home
    from hermes_cli.gateway import _profile_name_from_home
    default = _get_platform_default_hermes_home().resolve()
    home = home.resolve()
    if home == default:
        return ""
    root = default
    if not home.is_relative_to(default):
        root = home.parent.parent if home.parent.name == "profiles" else home
    if home != root:
        name = _profile_name_from_home(home, root)
        if name:
            # The default profile keeps the bare service name after it moves
            # under profiles/default; a move must not rename existing installs.
            return "" if name == "default" else name
    return hashlib.sha256(str(home).encode()).hexdigest()[:8]


@dataclass(frozen=True)
class ExistingService:
    backend: str
    start_argv: tuple[str, ...]
    running: bool = False


def _run(argv: list[str] | tuple[str, ...], deadline: float, *, encoding: str | None = "utf-8"):
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                          text=encoding is not None, encoding=encoding, errors="strict" if encoding else None,
                          creationflags=windows_hide_flags(), timeout=remaining(deadline), check=False)


def _verify_binding(verify, *args, **kwargs):
    try:
        return verify(*args, **kwargs)
    except (ValueError, TypeError, KeyError, AttributeError, ExpatError) as exc:
        reason = str(exc)
        raise RuntimeStartError(reason if reason in {
            "profile_mismatch", "service_account_mismatch", "service_disabled"
        } else "service_identity_unverified") from None


def _exists(path: Path) -> bool:
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def _systemd(home: Path, deadline: float) -> ExistingService | None:
    from hermes_cli import gateway as gw
    from hermes_cli.service_manager import _s6_running
    from hermes_cli.gateway_runtime_service_identity import ForeignRoot, SYSTEMD_IDENTITY_PROPERTIES, verify_systemd
    if _s6_running():
        raise RuntimeStartError("external_supervisor")
    suffix = service_suffix(home)
    unit = f"hermes-gateway{'-' + suffix if suffix else ''}.service"
    paths = (Path.home() / ".config/systemd/user" / unit, Path("/etc/systemd/system") / unit)
    # On non-systemd hosts there is no manager to own transient units. Installed
    # definitions still count: a broken manager is not permission to bypass one.
    # Every Hermes entrypoint ensures the gateway, so a host with no installed unit must not
    # touch the service manager at all (a headless runner has no user bus to answer it).
    # With a unit installed anywhere, both scopes are asked: two claiming the name is a conflict.
    installed = (*paths, Path("/usr/lib/systemd/system") / unit, Path("/lib/systemd/system") / unit)
    if not any(_exists(p) for p in installed):
        return None
    found = []
    for system in (False, True):
        command = gw._systemctl_cmd(system)
        result = _run([*command, "show", unit, "--no-pager", "--all",
                       "--property=LoadState,ActiveState,SubState,UnitFileState," + ",".join(SYSTEMD_IDENTITY_PROPERTIES)], deadline)
        props = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        if not _exists(paths[int(system)]) and (result.returncode or props.get("LoadState") == "not-found"):
            # Nothing installed in this scope: an unreachable or empty manager there has no
            # unit that could serve or block this home.
            continue
        if result.returncode or props.get("LoadState") != "loaded":
            raise RuntimeStartError("service_manager_unavailable")
        if props.get("UnitFileState") in {"masked", "masked-runtime"}:
            raise RuntimeStartError("service_masked")
        state = props.get("ActiveState")
        if state == "deactivating":
            raise RuntimeStartError("service_draining", "draining")
        if state not in {"inactive", "active", "activating", "reloading", "failed"}:
            raise RuntimeStartError("service_state_unknown")
        if state == "failed":
            raise RuntimeStartError("service_failed")
        environment = _run([*command, "show-environment"], deadline)
        if environment.returncode:
            raise RuntimeStartError("service_identity_unverified")
        try:
            verify_systemd(props, environment.stdout, home, system=system)
        except ForeignRoot:
            # A unit named like ours but pinned to another HOME root belongs to a
            # different install (a sandbox HOME beside a real one); it neither serves
            # nor blocks this home.
            continue
        except ValueError as exc:
            reason = str(exc)
            raise RuntimeStartError(reason if reason in {
                "profile_mismatch", "service_account_mismatch"
            } else "service_identity_unverified") from None
        found.append(ExistingService("systemd", tuple([*command, "--no-ask-password", "start", unit]),
                                     state != "inactive"))
    if len(found) > 1:
        raise RuntimeStartError("service_scope_conflict", "conflict")
    return found[0] if found else None


def _s6(home: Path, deadline: float) -> ExistingService | None:
    """Find the container gateway slot that owns ``home``.

    TUI clients call ``ensure_gateway_runtime`` inside the Docker image too.
    They must request that s6 starts the registered slot, rather than falling
    through the Linux systemd probe and treating s6 as inaccessible.
    """
    from hermes_cli.service_manager import S6ServiceManager
    from hermes_cli.gateway_runtime_multiplex import implied_host_root

    # with-contenv is also the service run script's authority. The initiating
    # client may have selected a named profile or a different install root.
    try:
        container_home = Path("/run/s6/container_environment/HERMES_HOME").read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        raise RuntimeStartError("service_identity_unverified") from None
    if not container_home:
        raise RuntimeStartError("service_identity_unverified")
    root = Path(container_home).resolve()
    home = home.resolve()
    if home != root and home.parent != root / "profiles":
        raise RuntimeStartError("profile_mismatch")
    # A normal named profile belongs to the root multiplexer. Returning None
    # lets ensure select its host, including a first boot with no saved verdict.
    if home != root and implied_host_root(home) == root:
        return None
    profile = "default" if home == root else home.name
    manager = S6ServiceManager()
    service_name = f"gateway-{profile}"
    if not (manager.scandir / service_name).is_dir():
        raise RuntimeStartError("service_manager_unavailable")
    return ExistingService("s6", (service_name,), manager.is_running(service_name))


def _launchd(home: Path, deadline: float) -> ExistingService | None:
    import pwd
    suffix = service_suffix(home)
    label = f"ai.hermes.gateway{'-' + suffix if suffix else ''}"
    account = pwd.getpwuid(os.getuid())  # windows-footgun: ok — native launchd only
    account_home = Path(account.pw_dir)
    plist = account_home / "Library/LaunchAgents" / f"{label}.plist"
    from hermes_cli.gateway_runtime_service_identity import verify_launchd_loaded, verify_launchd_plist, read_definition
    installed = _exists(plist)
    domains = [f"gui/{os.getuid()}", f"user/{os.getuid()}"]  # windows-footgun: ok — native launchd only
    found = []
    loaded = []
    for domain in domains:
        result = _run(["launchctl", "print", f"{domain}/{label}"], deadline)
        if result.returncode == 0:
            loaded.append(result.stdout)
            found.append(ExistingService("launchd", ("launchctl", "kickstart", f"{domain}/{label}"),
                                         "state = running" in result.stdout))
            continue
        # launchctl's native absent-service code; other errors retain uncertainty.
        if result.returncode != 113:
            raise RuntimeStartError("service_manager_unavailable")
    if len(found) > 1:
        raise RuntimeStartError("service_scope_conflict", "conflict")
    if found:
        _verify_binding(verify_launchd_loaded, loaded[0], home, uid=os.getuid(), username=account.pw_name)  # windows-footgun: ok — native launchd only
        return found[0]
    if installed:
        definition = _verify_binding(plistlib.loads, read_definition(plist))
        _verify_binding(verify_launchd_plist, definition, label, home)
        # Load ONLY the existing file, never bootout/rewrite or kickstart -k.
        return ExistingService("launchd", ("launchctl", "bootstrap", domains[0], str(plist)))
    return None


def _windows_task_names(home: Path) -> tuple[str, ...]:
    """Scheduled Task names that can own *home*, current spelling first.

    The default profile keeps the bare task name after its move to
    ``<root>/profiles/default``. A pre-move install can also carry the old
    ``default`` suffix or a hash of the data root. A named profile must never
    claim the default profile's bare task.
    """
    from hermes_cli.gateway_windows import _TASK_NAME_DEFAULT

    home = home.resolve()
    suffixes = [service_suffix(home)]
    if home.name == "default" and home.parent.name == "profiles":
        suffixes.extend(["default", service_suffix(home.parent.parent)])
    suffixes.append(hashlib.sha256(str(home).encode()).hexdigest()[:8])
    names: list[str] = []
    for suffix in suffixes:
        name = f"{_TASK_NAME_DEFAULT}_{suffix}" if suffix else _TASK_NAME_DEFAULT
        if name not in names:
            names.append(name)
    return tuple(names)


def _windows_task_definition(xml: str) -> tuple[Path | None, bool, str]:
    """Action path, enabled flag, and user from a task XML export (best effort)."""
    import xml.etree.ElementTree as ET

    try:
        task = ET.fromstring(xml)
    except ET.ParseError:
        return None, False, ""
    ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    enabled = task.findtext("t:Settings/t:Enabled", "true", ns) == "true"
    user = task.findtext("t:Principals/t:Principal/t:UserId", "", ns)
    args = task.findtext("t:Actions/t:Exec/t:Arguments", "", ns)
    match = re.fullmatch(r'//B //Nologo "([^"\r\n]+)"', args)
    return (Path(match[1]) if match else None), enabled, user


def _windows_path_owned(path: Path, roots: tuple[Path, ...]) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    return any(resolved.is_relative_to(root) for root in roots)


def _enable_windows_task(name: str, deadline: float) -> None:
    from hermes_cli.gateway_windows import _decode_schtasks_output

    result = _run(["schtasks.exe", "/Change", "/TN", name, "/ENABLE"], deadline, encoding=None)
    if result.returncode:
        detail = _decode_schtasks_output((result.stderr or b"") + (result.stdout or b"")).strip()
        logger.warning("could not enable Scheduled Task %s: %s", name, detail or "schtasks refused")
        raise RuntimeStartError("service_disabled")


def _windows(home: Path, deadline: float) -> ExistingService | None:
    from hermes_cli.gateway_windows import (
        _decode_schtasks_output, reconcile_scheduled_task, scheduled_task_drift,
    )
    from hermes_cli.gateway_runtime_service_identity import verify_windows_task

    home = home.resolve()
    names = _windows_task_names(home)
    default_profile = home.name == "default" and home.parent.name == "profiles"
    roots = (home, home.parent.parent) if default_profile else (home,)

    def query(refusal: str, *argv: str) -> str:
        # schtasks/whoami write the console code page, and /XML declares UTF-16 over those bytes:
        # decode like the drift check does (#116193) instead of the locale codec or raw bytes (#139083).
        result = _run(list(argv), deadline, encoding=None)
        if result.returncode:
            raise RuntimeStartError(refusal)
        return _decode_schtasks_output(result.stdout or b"")

    rows = list(csv.reader(io.StringIO(query("service_manager_unavailable", "schtasks.exe", "/Query", "/FO", "CSV", "/NH"))))
    if any(len(row) != 3 for row in rows if row):
        raise RuntimeStartError("service_state_unknown")
    present = [name for name in names if any(row and row[0].lstrip("\\") == name for row in rows)]
    if not present:
        # A Startup-folder entry (the fallback when Scheduled Task install was declined/blocked) is login
        # persistence only, with no start verb or identity to verify. Starting a stopped owner is the
        # same detached direct spawn manual `hermes gateway start` uses beside it; the unmanaged path
        # pins the explicit home and refuses a job-bound (no-breakaway) child, and the runtime lock
        # plus host attach arbitrate against the entry firing again at the next login.
        return None

    unverified = "service_identity_unverified"
    accounts = list(csv.reader(io.StringIO(query(unverified, "whoami.exe", "/USER", "/FO", "CSV", "/NH"))))
    if len(accounts) != 1 or len(accounts[0]) != 2:
        raise RuntimeStartError("service_identity_unverified")
    account, sid = accounts[0]

    selected: tuple[str, str, bool, Path | None] | None = None
    refusal = ""
    for name in present:
        definition = query(unverified, "schtasks.exe", "/Query", "/TN", name, "/XML")
        path, enabled, user = _windows_task_definition(definition)
        if not user:
            refusal = refusal or "service_identity_unverified"
            continue
        if user.casefold() not in {account.casefold(), sid.casefold()}:
            refusal = "service_account_mismatch"
            continue
        if path is None:
            refusal = refusal or "service_identity_unverified"
            continue
        if not _windows_path_owned(path, roots):
            refusal = "profile_mismatch"
            continue
        selected = (name, definition, enabled, path)
        break
    if selected is None:
        raise RuntimeStartError(refusal or "service_identity_unverified")

    name, definition, enabled, path = selected
    if not enabled:
        logger.info("enabling disabled Hermes Scheduled Task %s", name)
        _enable_windows_task(name, deadline)
        definition = query(unverified, "schtasks.exe", "/Query", "/TN", name, "/XML")
        path, enabled, user = _windows_task_definition(definition)
        if not enabled:
            raise RuntimeStartError("service_disabled")

    launcher_missing = path is None or not _exists(path)
    drift = scheduled_task_drift(name, home=home)
    if launcher_missing or drift:
        logger.info("repairing Hermes Scheduled Task %s (%s)", name,
                    "launcher missing" if launcher_missing else "; ".join(drift))
        if not reconcile_scheduled_task(name, home=home, force=launcher_missing, quiet=True):
            raise RuntimeStartError("service_identity_unverified")
        definition = query(unverified, "schtasks.exe", "/Query", "/TN", name, "/XML")

    try:
        _verify_binding(verify_windows_task, definition, home, account, sid)
    except (RuntimeStartError, OSError) as exc:
        if getattr(exc, "reason", "") == "service_account_mismatch":
            raise
        # A disabled/nudged registration can verify differently after schtasks
        # normalizes it; one forced rebuild from the current template is the
        # repair an operator would run, and it stays inside this install's home.
        if not reconcile_scheduled_task(name, home=home, force=True, quiet=True):
            raise
        definition = query(unverified, "schtasks.exe", "/Query", "/TN", name, "/XML")
        _verify_binding(verify_windows_task, definition, home, account, sid)
    return ExistingService("windows", ("schtasks.exe", "/Run", "/TN", name))


def _no_supervisor(home: Path, deadline: float) -> None:
    """Android/Termux has no service manager (main refuses `gateway install/start` there and says
    "Run manually: hermes gateway"): an unmanaged detached start is its only owner. Python 3.13+
    reports ``sys.platform == "android"``; older Termux interpreters report linux and reach the
    systemd probe, which finds no unit and lands on the same unmanaged start."""


def discover_existing_gateway_service(home: Path, *, deadline: float) -> ExistingService | None:
    from hermes_cli.service_manager import _s6_running

    backend = _s6 if _s6_running() else {"linux": _systemd, "darwin": _launchd, "win32": _windows,
                                         "android": _no_supervisor}.get(sys.platform)
    if backend is None:
        raise RuntimeStartError("unsupported_supervisor_platform")
    try:
        return backend(home, deadline)
    except subprocess.TimeoutExpired:
        raise TimeoutError from None
    except (OSError, ValueError) as exc:
        raise RuntimeStartError("service_manager_unavailable") from exc


def start_existing_gateway_service(service: ExistingService, *, deadline: float) -> None:
    """Request start once; only live control readiness can establish success."""
    if service.running:
        return
    if service.backend == "s6":
        from hermes_cli.service_manager import S6ServiceManager
        try:
            S6ServiceManager().start(service.start_argv[0])
        except subprocess.TimeoutExpired:
            raise TimeoutError from None
        except (OSError, RuntimeError, ValueError) as exc:
            raise RuntimeStartError("service_start_failed") from exc
        return
    try:
        result = _run(service.start_argv, deadline, encoding=None)
    except subprocess.TimeoutExpired:
        raise TimeoutError from None
    except OSError as exc:
        raise RuntimeStartError("service_start_failed") from exc
    if result.returncode:
        raise RuntimeStartError("service_start_failed")
