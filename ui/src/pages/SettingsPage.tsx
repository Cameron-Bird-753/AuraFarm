import { PAGE_MS } from '../api/refresh'
import { LoadError } from '../app/LoadError'
import { OldData } from '../app/OldData'
import { hubStatusText } from '../app/Shell'
import { TODOS } from '../app/todos'
import { ChangePassword } from '../auth/ChangePassword'
import { getInstances } from '../data'
import { useFeatureData } from '../data/useFeatureData'
import { useHubState } from '../data/useHubMode'
import { HealthBadge } from '../services/HealthBadge'
import { reasonText } from '../services/reasons'

/** The adapter instances table. */
function Instances() {
  const { result, error, old, retry } = useFeatureData(getInstances, PAGE_MS)
  if (error !== null) {
    return <LoadError what="adapter instances" message={error} onRetry={retry} />
  }
  if (result === null) {
    return <p className="page-note">Loading adapter instances…</p>
  }
  if (result.data.length === 0) {
    return <p className="page-note">No adapter instances are configured.</p>
  }
  return (
    <>
      <OldData of={[old]} />
      <div className="table-scroll">
        <table className="todo-table" aria-label="Adapter instances">
          <thead>
            <tr>
              <th scope="col">Instance</th>
              <th scope="col">Adapter</th>
              <th scope="col">Version</th>
              <th scope="col">Category</th>
              <th scope="col">Capabilities</th>
              <th scope="col">Health</th>
              <th scope="col">Checked</th>
            </tr>
          </thead>
          <tbody>
            {result.data.map((row) => (
              <tr key={row.key}>
                <td>{row.key}</td>
                <td>{row.adapter_name}</td>
                <td>{row.version}</td>
                <td>{row.category.join(', ')}</td>
                <td>{row.capabilities.join(', ')}</td>
                <td>
                  <HealthBadge status={row.health.status} />
                  {row.health.reason !== null && ` ${reasonText(row.health.reason)}`}
                </td>
                <td>{new Date(row.health.checked_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

/**
 * Settings: hub version, mode and contract (from `/api/health`), your password, the adapter
 * instances (`/api/instances`), and the "Not built yet" table rendered from
 * `todos.ts`.
 */
export function SettingsPage() {
  const hub = useHubState()
  return (
    <>
      <h3>Hub</h3>
      {(hub.state !== 'up' || hub.oldNews !== null) && (
        <p className="page-note">{hubStatusText(hub)}</p>
      )}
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
      <ChangePassword />
      <h3>Adapter instances</h3>
      <Instances />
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
