import { TodoBadge } from '../app/TodoBadge'
import { TODOS } from '../app/todos'
import { useHubState } from '../data/useHubMode'

/**
 * Settings: hub version, mode and contract (from `/api/health`), the adapter
 * instances (no endpoint yet, nothing is fetched), and the "Not built yet"
 * table rendered from `todos.ts`.
 */
export function SettingsPage() {
  const hub = useHubState()
  return (
    <>
      <h3>Hub</h3>
      {hub.state === 'checking' && <p className="page-note">Checking hub…</p>}
      {hub.state === 'down' && <p className="page-note">Hub unreachable</p>}
      {hub.state === 'up' && (
        <dl className="settings-hub">
          <dt>Version</dt>
          <dd>{hub.health.version}</dd>
          <dt>Mode</dt>
          <dd>{hub.health.mode}</dd>
          <dt>Contract</dt>
          <dd>{hub.health.contract}</dd>
        </dl>
      )}
      <h3>Adapter instances</h3>
      <p className="page-note">
        <TodoBadge needs="/api/instances" id="settings-instances" />
      </p>
      <h3>Not built yet</h3>
      <div className="table-scroll">
        <table className="todo-table">
          <thead>
            <tr>
              <th scope="col">Page</th>
              <th scope="col">What</th>
              <th scope="col">Needs</th>
              <th scope="col">Roadmap</th>
            </tr>
          </thead>
          <tbody>
            {TODOS.map((todo) => (
              <tr key={todo.id}>
                <td>{todo.page}</td>
                <td>{todo.text}</td>
                <td>{todo.needs}</td>
                <td>{todo.roadmap}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
