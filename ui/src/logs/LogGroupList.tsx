import type { LogGroup } from '../data/logs'
import { formatTime, origin } from './format'

/** Similar lines with their number, largest group first. */
export function LogGroupList({ groups }: { groups: readonly LogGroup[] }) {
  return (
    <ol className="logs-list" aria-label="Similar lines">
      {groups.map((group) => (
        <li key={`${group.app}|${group.first_at}|${group.last_at}|${group.text}`} className="logs-line">
          <strong className="logs-time">
            {group.count.toLocaleString()} {group.count === 1 ? 'line' : 'lines'}
          </strong>
          <span className="logs-severity" data-severity={group.severity}>
            {group.severity}
          </span>
          <span className="logs-origin">
            {origin(group)}
            {group.source === 'demo' && <span className="logs-demo">demo</span>}
          </span>
          <span className="logs-text">{group.text === '' ? '(empty line)' : group.text}</span>
          <span className="logs-seen">
            first seen {formatTime(group.first_at)}, last {formatTime(group.last_at)}
          </span>
        </li>
      ))}
    </ol>
  )
}
