// A git binary that could not be STARTED is a local problem, not a network one.
//
// The Desktop's git calls run the binary directly; when the spawn itself fails
// the error names an errno the user can act on ("git is not installed here",
// "that file is not executable"), not the network error the same call would
// produce once git is running. The message is shown verbatim, so it has to be
// actionable on its own.

/** Error kind for a git binary that could not be started. */
export const GIT_UNUSABLE = 'git_unusable'

/**
 * A local explanation of a spawn-level git failure, or null when the error is
 * not one this install can explain.
 *
 * ENOENT (the binary is not there), EACCES/EPERM (it is there but cannot be
 * run) and ENOEXEC (it is not a valid executable for this machine) are the three
 * the user can do something about; anything else belongs to the caller.
 */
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
