import { mkdirSync, mkdtempSync, rmSync, utimesSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { afterEach, expect, it } from 'vitest'

import { findTool, installRoot, platformDefaultHome, storeCandidates } from '../scripts/pm-exec.mjs'

const directories = []
afterEach(() => {
  for (const path of directories.splice(0)) rmSync(path, { recursive: true, force: true })
})

function temporary(prefix = 'pm-exec-') {
  const directory = mkdtempSync(join(tmpdir(), prefix))
  directories.push(directory)
  return directory
}

it('defaults to %LOCALAPPDATA%\\hermes on Windows and ~/.hermes elsewhere', () => {
  const userHome = join(temporary(), 'user')
  const localAppData = join(userHome, 'AppData', 'Local')
  expect(platformDefaultHome({ LOCALAPPDATA: localAppData }, userHome, 'win32'))
    .toBe(join(localAppData, 'hermes'))
  expect(platformDefaultHome({}, userHome, 'win32')).toBe(join(userHome, 'AppData', 'Local', 'hermes'))
  expect(platformDefaultHome({}, userHome, 'linux')).toBe(join(userHome, '.hermes'))
  expect(platformDefaultHome({ HERMES_DATA_DIR_SUFFIX: '-dev' }, userHome, 'linux'))
    .toBe(join(userHome, '.hermes-dev'))
})

it('accepts HERMES_INSTALL_DIR as the install root or as the checkout itself', () => {
  const checkout = join(temporary(), 'hermes-agent')
  mkdirSync(join(checkout, 'hermes_cli'), { recursive: true })
  writeFileSync(join(checkout, 'hermes_constants.py'), '')
  expect(installRoot({ HERMES_INSTALL_DIR: checkout })).toBe(dirname(checkout))
  expect(installRoot({ HERMES_INSTALL_DIR: dirname(checkout) })).toBe(dirname(checkout))
  expect(installRoot({}, checkout, 'linux')).toBe(join(checkout, '.hermes'))
})

it('reads the nearest install stamp and otherwise falls back to <install root>/tools', () => {
  const root = temporary()
  const store = join(root, 'store')
  const repo = join(root, 'hermes-agent')
  mkdirSync(repo, { recursive: true })
  writeFileSync(join(repo, 'install-stamp.json'), JSON.stringify({ runtimeDir: store }))
  const stamped = storeCandidates({}, { repoRoot: repo, userHome: join(root, 'user'), platformName: 'linux' })
  expect(stamped[0]).toBe(store)

  writeFileSync(join(repo, 'install-stamp.json'), JSON.stringify({ schemaVersion: 2 }))
  const installDir = join(root, 'install')
  const unstamped = storeCandidates({ HERMES_INSTALL_DIR: installDir }, {
    repoRoot: repo,
    userHome: join(root, 'user'),
    platformName: 'linux',
  })
  expect(unstamped[0]).toBe(join(installDir, 'tools'))

  // HERMES_RUNTIME_DIR is the store root itself, not a parent that holds tools/.
  const runtime = storeCandidates({ HERMES_RUNTIME_DIR: store }, {
    repoRoot: repo,
    userHome: join(root, 'user'),
    platformName: 'linux',
  })
  expect(runtime[0]).toBe(store)
  expect(runtime).not.toContain(join(store, 'tools'))
})

it('picks the newest installed version of the tool', () => {
  const store = temporary()
  const old = join(store, 'ruff-0.1.0-linux-x64')
  const fresh = join(store, 'ruff-0.2.0-linux-x64')
  mkdirSync(old, { recursive: true })
  mkdirSync(fresh, { recursive: true })
  writeFileSync(join(old, 'ruff'), '')
  writeFileSync(join(fresh, 'ruff'), '')
  utimesSync(old, new Date(1_000), new Date(1_000))
  utimesSync(fresh, new Date(2_000), new Date(2_000))
  const options = { repoRoot: temporary(), userHome: temporary(), platformName: 'linux' }
  expect(findTool('ruff', { HERMES_RUNTIME_DIR: store }, options)).toBe(join(fresh, 'ruff'))
  expect(findTool('missing', { HERMES_RUNTIME_DIR: store }, options)).toBe(null)
})
