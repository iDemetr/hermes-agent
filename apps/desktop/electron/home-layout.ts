// home-layout.ts — the desktop's read-only view of the Hermes home layout contract.
//
// `hermes_home_layout.py` is the authority for what lives where under a Hermes home, and
// `scripts/generate_home_layout_contract.py` emits it as JSON next to this file. Importing the
// JSON statically (esbuild inlines it) means a packaged app carries the contract it was built
// with: no file to find at runtime, and no second copy of a destination to drift.
//
// What this replaced: `logs/update_receipts` was spelled by hand in three Electron modules, and
// the same join lived in two update shims and three Python modules. A destination spelled at a
// call site is the defect `hermes_home_layout` exists to prevent; this module makes the desktop
// ask for the NAME the way `hermes_constants.get_data_root_path` already does in Python.
//
// Scope: this resolves ROOTS and names, not ladders. The caller hands in an already-normalised
// data root (`resolveDesktopHermesHome` normalises a `profiles/<name>` home UP to the root holding
// it, and the receipt store is install-wide), and `contract_path` returns the contract's
// DESTINATION — the writer's spelling — never a legacy rung. A reader that must tolerate an
// unmigrated spelling asks for `contractRelativePaths()` and walks it, which is why that function
// returns both spellings in the same order Python's `home_data_layout.contract_relpaths` does.

import path from 'node:path'

import contract from './home-layout.contract.json'

export type HomeLayoutSide = 'profile' | 'data' | 'install'

interface SideContract {
  categories: { name: string }[]
  root_entries: Record<string, string>
  identity_files: string[]
  markers: string[]
  subcategories: { name: string }[]
}

const SIDES = contract.sides as unknown as Record<HomeLayoutSide, SideContract>

/** Every home-relative path *name* may live at: contract destination first, root spelling second.
 *  Throws for a name the contract does not declare — a reader that drifted from the tables must
 *  fail loudly rather than guess a spelling, which is the rule the Python resolver states as
 *  `KeyError`. */
export function contractRelativePaths(name: string, side: HomeLayoutSide = 'data'): string[] {
  const table = SIDES[side]

  if (!table) {
    throw new Error(`home layout contract has no "${side}" side`)
  }

  if (Object.prototype.hasOwnProperty.call(table.root_entries, name)) {
    const destination = table.root_entries[name]

    return destination === name ? [name] : [destination, name]
  }

  if (
    table.categories.some((category) => category.name === name) ||
    table.identity_files.includes(name) ||
    table.markers.includes(name)
  ) {
    return [name]
  }

  throw new Error(
    `"${name}" is not declared in the ${side} home layout contract ` +
      '(hermes_home_layout.py); add the row there instead of spelling the path here',
  )
}

/** The path *name* resolves to under *root* on *side* — the contract DESTINATION. */
export function contractPath(root: string, name: string, side: HomeLayoutSide = 'data'): string {
  return path.join(root, contractRelativePaths(name, side)[0])
}

/** The install-wide receipt store (`<data root>/logs/update_receipts`): one directory for `hermes
 *  update` and `hermes pm` runs, read by `hermes pm status` and by this app. */
export function updateReceiptsDir(dataRoot: string): string {
  return contractPath(dataRoot, 'update_receipts', 'data')
}
