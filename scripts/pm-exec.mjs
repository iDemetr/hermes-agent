#!/usr/bin/env node
// Call a PM-installed tool from the machine's Hermes tool store.
// Used by the commit hooks so they work without editing PATH.
//
// The store is resolved the way `pm.environments.store_root` resolves it, in the same order:
// HERMES_RUNTIME_DIR (the store root itself), a `runtimeDir` in the nearest `install-stamp.json`,
// then `<install root>/tools`. The install root is HERMES_INSTALL_DIR (accepting the checkout
// itself, as `hermes_constants.get_install_root_dir` does) or the platform default --
// `%LOCALAPPDATA%\hermes` on Windows, `~/.hermes` elsewhere. Probing only `~/.hermes` is what
// made this script exit 69 on a Windows install whose store is `%LOCALAPPDATA%\hermes\tools`.
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { homedir, platform } from 'node:os';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');

/** The platform default data root (`hermes_constants._platform_default_hermes_home`). */
export function platformDefaultHome(env = process.env, userHome = homedir(), platformName = platform()) {
  const suffix = env.HERMES_DATA_DIR_SUFFIX || '';
  if (platformName === 'win32') {
    const base = (env.LOCALAPPDATA || '').trim() || join(userHome, 'AppData', 'Local');
    return join(base, 'hermes' + suffix);
  }
  return join(userHome, '.hermes' + suffix);
}

/** The install root: HERMES_INSTALL_DIR when set (checkout -> parent), else the platform default. */
export function installRoot(env = process.env, userHome = homedir(), platformName = platform()) {
  const raw = (env.HERMES_INSTALL_DIR || '').trim();
  if (!raw) return platformDefaultHome(env, userHome, platformName);
  const directory = resolve(raw);
  // install.sh has long spelled HERMES_INSTALL_DIR as the checkout itself.
  return existsSync(join(directory, 'hermes_constants.py')) && existsSync(join(directory, 'hermes_cli'))
    ? dirname(directory)
    : directory;
}

/** Candidate store roots, most specific first, deduplicated. */
export function storeCandidates(env = process.env, options = {}) {
  const repoRoot = options.repoRoot || REPO_ROOT;
  const userHome = options.userHome || homedir();
  const platformName = options.platformName || platform();
  const candidates = [];

  // HERMES_RUNTIME_DIR IS the store root (`pm.runtime` exports `str(store_root())`), not a parent.
  if (env.HERMES_RUNTIME_DIR) candidates.push(resolve(env.HERMES_RUNTIME_DIR));
  if (env.HERMES_INSTALL_ROOT) candidates.push(join(resolve(env.HERMES_INSTALL_ROOT), 'tools'));

  // The nearest install stamp: its runtimeDir when it names one, else the install root's tools/.
  const fallback = join(installRoot(env, userHome, platformName), 'tools');
  for (let directory = resolve(repoRoot); ; directory = dirname(directory)) {
    const stamp = join(directory, 'install-stamp.json');
    if (existsSync(stamp)) {
      let runtimeDir = null;
      try {
        runtimeDir = JSON.parse(readFileSync(stamp, 'utf8').replace(/^\uFEFF/, '')).runtimeDir;
      } catch {
        // An unreadable stamp falls through to the install root, like pm.environments.store_root.
      }
      candidates.push(runtimeDir ? resolve(runtimeDir) : fallback);
      break;
    }
    if (dirname(directory) === directory) break;
  }

  candidates.push(fallback);
  if (env.HERMES_HOME) candidates.push(join(resolve(env.HERMES_HOME), 'tools'));
  candidates.push(join(userHome, '.hermes', 'current', 'tools'));
  candidates.push(join(userHome, '.hermes', 'tools'));
  return [...new Set(candidates)];
}

/** The newest matching `<store>/<tool>-<version>/<tool>[.exe]`, or null. */
export function findTool(tool, env = process.env, options = {}) {
  const ext = (options.platformName || platform()) === 'win32' ? '.exe' : '';
  for (const store of storeCandidates(env, options)) {
    if (!existsSync(store)) continue;
    const matches = [];
    for (const entry of readdirSync(store, { withFileTypes: true })) {
      if (!entry.isDirectory() || !entry.name.startsWith(tool + '-')) continue;
      const directory = join(store, entry.name);
      const bin = join(directory, tool + ext);
      if (existsSync(bin)) matches.push({ bin, mtime: statSync(directory).mtimeMs });
    }
    if (matches.length) return matches.sort((a, b) => b.mtime - a.mtime)[0].bin;
  }
  return null;
}

function main() {
  const [tool, ...args] = process.argv.slice(2);
  if (!tool) {
    process.stderr.write('usage: node scripts/pm-exec.mjs <tool> [args...]\n');
    process.exit(64);
  }
  const bin = findTool(tool);
  if (!bin) {
    process.stderr.write(
      `${tool} is not installed in the Hermes tool store.\n` +
      `Run \`hermes pm install --tools-only\` (or \`. ./activate.ps1\` / \`source ./activate\`) first.\n` +
      `Looked in:\n${storeCandidates().map((store) => `  ${store}\n`).join('')}`);
    process.exit(69);
  }
  const result = spawnSync(bin, args, { stdio: 'inherit' });
  process.exit(result.status ?? 1);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
