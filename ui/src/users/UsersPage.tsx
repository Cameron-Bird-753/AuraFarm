import { useCallback, useEffect, useRef, useState } from 'react'

import type { HubUser } from '../api/types'
import { LoadError } from '../app/LoadError'
import { TodoBadge } from '../app/TodoBadge'
import { useWriteLimit, WriteLimit } from '../auth/limits'
import { useSession } from '../auth/useSession'
import { getUsers } from '../data'
import { AddUser } from './AddUser'
import { ROLES, TIERS } from './roles'
import { UserRow } from './UserRow'
import './users.css'

/**
 * The user list; `reload` reads it again and keeps the old one on screen meanwhile.
 * A change that is answered after the page has gone (a sign-out) reads nothing.
 */
function useUsers() {
  const [users, setUsers] = useState<HubUser[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const running = useRef<AbortController | null>(null)
  const mounted = useRef(false)

  const reload = useCallback(() => {
    if (!mounted.current) {
      return
    }
    running.current?.abort()
    const controller = new AbortController()
    running.current = controller
    setError(null)
    getUsers(controller.signal)
      .then((list) => {
        if (!controller.signal.aborted) {
          setUsers(list)
          setError(null)
        }
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : String(reason))
        }
      })
  }, [])

  useEffect(() => {
    mounted.current = true
    reload()
    return () => {
      mounted.current = false
      running.current?.abort()
    }
  }, [reload])

  return { users, error, reload }
}

function ManageUsers() {
  const { session } = useSession()
  const { users, error, reload } = useUsers()
  const self = session.state === 'signed-in' ? session.user.username : null
  return (
    <div className="users-manage">
      <section aria-labelledby="users-list-title">
        <h3 id="users-list-title">Users</h3>
        {error !== null && <LoadError what="users" message={error} onRetry={reload} />}
        {users === null && error === null && <p className="users-note">Loading users…</p>}
        {users !== null && users.length === 0 && <p className="users-note">No users yet.</p>}
        {users !== null && users.length > 0 && (
          <ul className="users-list" aria-labelledby="users-list-title">
            {users.map((user) => (
              <UserRow
                key={user.id}
                user={user}
                isSelf={user.username === self}
                onChanged={reload}
              />
            ))}
          </ul>
        )}
      </section>
      <AddUser onAdded={reload} />
    </div>
  )
}

/** The roles of the roadmap: a built-in table, not what the hub checks today. */
function PlannedRoles() {
  return (
    <section aria-labelledby="users-roles-title">
      <h3 id="users-roles-title">Planned roles</h3>
      <p className="users-note">
        Today there are two: an admin may do everything, a viewer may look at everything but the
        users. The roadmap plans these:
      </p>
      <TodoBadge needs="a tier on each hub route" id="users-rbac" />
      <div className="users-scroll" role="region" aria-labelledby="users-roles-title" tabIndex={0}>
        <table className="users-table">
          <caption className="users-note">
            What each role may do, by permission tier
          </caption>
          <thead>
            <tr>
              <th scope="col">Role</th>
              {TIERS.map((tier) => (
                <th key={tier} scope="col">
                  {tier}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ROLES.map((role) => (
              <tr key={role.name}>
                <th scope="row">
                  {role.name}
                  <span className="users-note"> {role.who}</span>
                </th>
                {role.grants.map((grant, index) => (
                  <td key={TIERS[index]}>{grant}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** Users and roles, for admins: the hub's users, a form to add one, and the planned roles. */
export function UsersPage() {
  const { session } = useSession()
  const limit = useWriteLimit()
  if (limit === 'viewer') {
    return <WriteLimit />
  }
  const loginOff = session.state === 'signed-in' && session.auth === 'off'
  return (
    <div className="users">
      {loginOff && <p className="page-note">Login is off</p>}
      <WriteLimit />
      {!loginOff && limit === null && <ManageUsers />}
      <PlannedRoles />
    </div>
  )
}
