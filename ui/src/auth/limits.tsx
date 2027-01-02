import './auth.css'
import { useSession } from './useSession'

/**
 * Why this user cannot write now, or null when they can. The hub decides; this
 * only hides or disables what it would refuse.
 */
export function useWriteLimit(): 'viewer' | 'hub-down' | null {
  const { session } = useSession()
  if (session.state !== 'signed-in') {
    return 'hub-down'
  }
  return session.user.role === 'admin' ? null : 'viewer'
}

/** The line next to controls that cannot be used now; nothing when they can. */
export function WriteLimit() {
  const limit = useWriteLimit()
  if (limit === null) {
    return null
  }
  return (
    <p className="write-limit">
      {limit === 'viewer' ? 'Only an admin can do this' : 'Hub unreachable'}
    </p>
  )
}
