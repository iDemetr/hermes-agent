"""Dependency payload is install-side: binding a profile scope never re-points it.

``installs/`` is machine payload, declared install-side in the layout contract, so
every process shares the one copy on the install root -- including one serving a
named or context profile. What a bound scope still redirects is the DATA-root home
itself, which is what the profile/plugin readers resolve.
"""

from pm import environments as runtime_paths
from pm.publication import PluginSelection
from hermes_cli.runtime_state import recover_publication, runtime_lock
from hermes_constants import reset_hermes_home_override, set_hermes_home_override
from pm import paths, plugins_state


def test_context_home_publication_recovers_from_its_own_process(tmp_path, monkeypatch):
    install_root = tmp_path / "machine"
    process_home = tmp_path / "process-home"
    context_home = tmp_path / "context-home"
    context_home.mkdir()
    project = tmp_path / "repo"
    project.mkdir()
    config = context_home / "config.yaml"
    original = b"plugins:\n  enabled: [old]\n"
    config.write_bytes(original)
    monkeypatch.setenv("HERMES_INSTALL_DIR", str(install_root))
    monkeypatch.setenv("HERMES_HOME", str(process_home))
    monkeypatch.setattr(paths, "repo_root", lambda: project)
    process_state = runtime_paths.install_state_dir(project)
    assert process_state.is_relative_to(install_root / "installs")
    token = set_hermes_home_override(context_home)
    try:
        # A bound context home shares this install's payload instead of
        # staging a second installs/<key>/ tree of its own.
        assert runtime_paths.install_state_dir(project) == process_state
        assert plugins_state.enabled_plugins_ordered() == {
            context_home / "plugins": ["old"],
        }
        with runtime_lock(project):
            PluginSelection({"home": str(config.parent), "enabled": ["new"], "disabled": []}).publish(project)
        assert config.read_bytes() != original
    finally:
        reset_hermes_home_override(token)

    # A process launched in the context home finds that same install-side state:
    # on a split install the install root does not follow HERMES_HOME.
    monkeypatch.setenv("HERMES_HOME", str(context_home))
    assert runtime_paths.install_state_dir(project) == process_state
    token = set_hermes_home_override(context_home)
    try:
        with runtime_lock(project):
            recover_publication(project)
    finally:
        reset_hermes_home_override(token)
    assert config.read_bytes() == original
    assert not (process_state / "publication.json").exists()


def test_install_payload_ignores_a_bound_profile_scope(tmp_path, monkeypatch):
    """Regression: a bound profile scope re-pointed `installs` at the data root.

    The residue landed at ``<data root>/installs/<key>/`` -- a category the layout
    contract declares install-side only -- beside the complete copy on the install
    root, and the payload pass had already run, so nothing re-cleaned it.
    """
    install_root = tmp_path / "machine"
    data_root = tmp_path / "data"
    profile = data_root / "profiles" / "worker"
    profile.mkdir(parents=True)
    project = tmp_path / "repo"
    monkeypatch.setenv("HERMES_INSTALL_DIR", str(install_root))
    monkeypatch.setenv("HERMES_HOME", str(data_root))

    installs = install_root / "installs"
    assert runtime_paths.installs_root() == installs

    token = set_hermes_home_override(profile)
    try:
        # The home still follows the bound scope -- that is what the profile and
        # plugin readers need. Machine payload must not follow it.
        assert runtime_paths.dependency_home_boundary() == data_root
        assert runtime_paths.dependency_home_root() == data_root
        assert runtime_paths.installs_root() == installs
        assert runtime_paths.install_state_dir(project) == installs / runtime_paths.install_key(project)
        # Three separate questions, three resolvers. A bound scope moves the data-root pair
        # (it is scoped to the profile's install root) and does NOT move machine payload.
        # plugin_profiles_root is the data-root pair's ``profiles`` segment, so it tracks it.
        assert runtime_paths.plugin_profiles_root() == data_root / "profiles"
    finally:
        reset_hermes_home_override(token)

    assert runtime_paths.installs_root() == installs
    assert runtime_paths.install_state_dir(project) == installs / runtime_paths.install_key(project)
    # Unscoped, the data-root resolvers land on the install root -- that is the
    # single-tree arrangement, where the two roots are one directory.
    assert runtime_paths.plugin_profiles_root() == install_root / "profiles"


def test_named_context_profile_shares_its_install_root(tmp_path, monkeypatch):
    home = tmp_path / "home"
    profile = home / "profiles" / "worker"
    profile.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(home))
    project = tmp_path / "repo"
    state = runtime_paths.install_state_dir(project)
    token = set_hermes_home_override(profile)
    try:
        assert runtime_paths.install_state_dir(project) == state
    finally:
        reset_hermes_home_override(token)
