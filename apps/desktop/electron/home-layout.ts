// Read-only view of the Hermes home layout contract (home-layout.contract.json,
// generated from hermes_home_layout.py). Callers must ask for a NAME, not spell
// a destination by hand; this resolves roots and names, not legacy ladders.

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

/** Every home-relative path *name* may live at: contract destination first,
 *  root spelling second. Throws for undeclared names rather than guess. */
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
