// A git binary that could not be STARTED is a local problem, not a network one;
// the message is shown verbatim, so it must name an actionable errno on its own.

/** Error kind for a git binary that could not be started. */
export const GIT_UNUSABLE = 'git_unusable'

/** Local explanation of a spawn-level git failure, or null when not one this
 *  install can explain. ENOENT/EACCES/EPERM/ENOEXEC are actionable; anything
 *  else belongs to the caller. */
export function describeGitSpawnFailure(error: NodeJS.ErrnoException | undefined, gitBinary: string): string | null {
  const code = error?.code

  if (code === 'ENOENT') {
    return `git was not found at ${gitBinary}`
  }

  if (code === 'EACCES' || code === 'EPERM') {
    return `git at ${gitBinary} cannot be executed by this user`
  }

  if (code === 'ENOEXEC') {
    return `${gitBinary} is not a valid executable on this machine`
  }

  return null
}
