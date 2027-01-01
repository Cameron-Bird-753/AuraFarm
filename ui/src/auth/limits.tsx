import './auth.css'
import { useSession } from './useSession'

/**
 * False only for a signed-in viewer. The hub decides; this only hides or
 * disables what it would refuse.
 */
export function useCanWrite(): boolean {
  const { session } = useSession()
  return session.state !== 'signed-in' || session.user.role === 'admin'
}

/** The line next to controls that a viewer cannot use; nothing for anyone else. */
export function AdminOnly() {
  return useCanWrite() ? null : <p className="admin-only">Only an admin can do this</p>
}
