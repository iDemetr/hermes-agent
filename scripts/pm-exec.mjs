#!/usr/bin/env node
// Call a PM-installed tool from the machine's Hermes tool store.
// Used by the commit hooks so they work without editing PATH.
import { existsSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { homedir, platform, arch } from 'node:os';
import { spawnSync } from 'node:child_process';

const [tool, ...args] = process.argv.slice(2);
if (!tool) {
  process.stderr.write('usage: node scripts/pm-exec.mjs <tool> [args...]\n');
  process.exit(64);
}

const ext = platform() === 'win32' ? '.exe' : '';

// Where the store lives, in the same order pm/hermes_constants resolves it:
// HERMES_INSTALL_ROOT / HERMES_RUNTIME_DIR when set, then the install stamp's
// runtimeDir, else the platform default of the data root's tools/.
function storeCandidates() {
  const candidates = [];
  const runtime = process.env.HERMES_RUNTIME_DIR || process.env.HERMES_INSTALL_ROOT;
  if (runtime) candidates.push(join(runtime, 'tools'));
  const home = process.env.HERMES_HOME || homedir();
  if (process.env.HERMES_HOME) candidates.push(join(process.env.HERMES_HOME, 'tools'));
  candidates.push(join(homedir(), '.hermes', 'current', 'tools'));
  candidates.push(join(homedir(), '.hermes', 'tools'));
  return candidates;
}

function findTool() {
  for (const store of storeCandidates()) {
    if (!existsSync(store)) continue;
    const matches = [];
    for (const entry of readdirSync(store, { withFileTypes: true })) {
      if (!entry.isDirectory() || !entry.name.startsWith(tool + '-')) continue;
      const dir = join(store, entry.name);
      const bin = join(dir, tool + ext);
      if (existsSync(bin)) matches.push({ bin, mtime: statSync(dir).mtimeMs });
    }
    if (matches.length) return matches.sort((a, b) => b.mtime - a.mtime)[0].bin;
  }
  return null;
}

const bin = findTool();
if (!bin) {
  process.stderr.write(
    `${tool} is not installed in the Hermes tool store.\n` +
    `Run \`hermes pm install --tools-only\` (or \`. ./activate.ps1\` / \`source ./activate\`) first.\n`);
  process.exit(69);
}

const result = spawnSync(bin, args, { stdio: 'inherit' });
process.exit(result.status ?? 1);
