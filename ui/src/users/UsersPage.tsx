import { TodoBadge } from '../app/TodoBadge'
import { getUsers } from '../data'
import { useFeatureData } from '../data/useFeatureData'
import { ROLES, TIERS } from './roles'
import './users.css'

/** Users and roles: the role matrix (built in) and sample users. Every edit control is disabled. */
export function UsersPage() {
  const { result, error } = useFeatureData(getUsers)
  const users = result?.data ?? []
  return (
    <div className="users">
      <div className="users-toolbar">
        <button type="button" disabled>
          Add user
        </button>
        <TodoBadge needs="auth and RBAC" id="users-rbac" />
      </div>

      <section aria-labelledby="users-roles-title">
        <h3 id="users-roles-title">Roles</h3>
        <div className="users-scroll">
          <table className="users-table">
            <caption className="users-note">
              What each role may do, by permission tier (from the roadmap).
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

      <section aria-labelledby="users-list-title">
        <h3 id="users-list-title">Users</h3>
        {error !== null && <p role="alert">Could not load users: {error}</p>}
        {result === null && error === null && <p className="users-note">Loading users…</p>}
        {result !== null && users.length === 0 && <p className="users-note">No users yet.</p>}
        {users.length > 0 && (
          <table className="users-table">
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Role</th>
                <th scope="col">Change role</th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => (
                <tr key={user.id}>
                  <td>{user.name}</td>
                  <td>{user.role}</td>
                  <td>
                    <select aria-label={`Role of ${user.name}`} value={user.role} disabled>
                      {ROLES.map((role) => (
                        <option key={role.name} value={role.name}>
                          {role.name}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  )
}
