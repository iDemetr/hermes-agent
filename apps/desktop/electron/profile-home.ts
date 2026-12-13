import { existsSync } from 'node:fs'
import path from 'node:path'

/**
 * The home a profile name resolves to under a Hermes root.
 *
 * After the default-profile move the root holds shared infrastructure only, and the
 * ``default`` profile lives at ``<root>/profiles/default`` — the same place the Python side
 * resolves it to. A root without that directory (a pre-move monolith, Docker's ``/opt/data``)
 * keeps the root itself as the default profile's home, so a request for ``default`` still
 * reaches a real home there.
 */
export function profileHomeInRoot(
  root: string,
  profile: string | null | undefined,
  options: { pathModule?: typeof path; fsModule?: { existsSync: (p: string) => boolean } } = {}
): string {
  const pathModule = options.pathModule || path
  const fsModule = options.fsModule || { existsSync }
  const name = String(profile || '').trim()

  if (!name || name === 'default') {
    const defaultHome = pathModule.join(root, 'profiles', 'default')
    const exists = options.fsModule ? options.fsModule.existsSync(defaultHome) : existsSync(defaultHome)

    return exists ? defaultHome : root
  }

  return pathModule.join(root, 'profiles', name)
}
