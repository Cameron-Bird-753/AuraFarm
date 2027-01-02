import { PAGE_MS } from '../api/refresh'
import { LoadError } from '../app/LoadError'
import { OldData } from '../app/OldData'
import { TodoBadge } from '../app/TodoBadge'
import { getResources } from '../data'
import { useFeatureData } from '../data/useFeatureData'
import { reasonText } from '../services/reasons'
import { formatBytes } from './bytes'
import { Sparkline } from './Sparkline'

function Bar({ value, max, label }: { value: number; max: number; label: string }) {
  const percent = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0
  return (
    <div
      className="bar"
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
    >
      <div className="bar-fill" style={{ width: `${percent}%` }} />
    </div>
  )
}

/** Host CPU and RAM, storage and WAN (not built yet), from `/api/resources`. */
export function ResourcePanels() {
  const { result, error, old, retry } = useFeatureData(getResources, PAGE_MS)
  const resources = result?.data
  const note = (count: number | undefined) => {
    if (count === undefined) {
      return error === null ? 'Loading…' : 'Not loaded.'
    }
    return count === 0 ? 'No data yet.' : null
  }
  const hostsNote = note(resources?.hosts.length)
  const poolsNote = note(resources?.pools.length)

  return (
    <div className="dash-panels">
      <OldData of={[old]} />
      {error !== null && <LoadError what="resources" message={error} onRetry={retry} />}
      {/* Above all panels: a failed instance is missing from hosts and storage alike. */}
      {resources !== undefined && resources.errors.length > 0 && (
        <p className="dash-empty dash-failed" role="alert">
          Could not be read:{' '}
          {resources.errors.map((item) => `${item.instance}: ${reasonText(item.reason)}`).join('; ')}
        </p>
      )}
      <section className="dash-panel" aria-labelledby="panel-hosts">
        <h3 id="panel-hosts">Host CPU and RAM</h3>
        {hostsNote !== null && <p className="dash-empty">{hostsNote}</p>}
        <ul className="dash-list">
          {resources?.hosts.map((host) => (
            <li key={`${host.instance}:${host.id}`}>
              <p className="dash-row-title">
                {host.name}
                {resources.hosts.filter((other) => other.name === host.name).length > 1 &&
                  ` (${host.instance})`}
              </p>
              <p className="dash-row-meta">CPU {host.cpuPct}%</p>
              <Bar value={host.cpuPct} max={100} label={`${host.name} CPU`} />
              {host.ramUsedBytes !== null && host.ramTotalBytes !== null && host.ramTotalBytes > 0 && (
                <>
                  <p className="dash-row-meta">
                    RAM {formatBytes(host.ramUsedBytes)} of {formatBytes(host.ramTotalBytes)}
                  </p>
                  <Bar
                    value={host.ramUsedBytes}
                    max={host.ramTotalBytes}
                    label={`${host.name} RAM`}
                  />
                </>
              )}
              <Sparkline values={host.cpuHistory} label={`${host.name} CPU, recent samples`} />
            </li>
          ))}
        </ul>
      </section>
      <section className="dash-panel" aria-labelledby="panel-pools">
        <h3 id="panel-pools">Storage</h3>
        {poolsNote !== null && <p className="dash-empty">{poolsNote}</p>}
        <ul className="dash-list">
          {resources?.pools.map((pool) => (
            <li key={pool.id}>
              <p className="dash-row-title">{pool.name}</p>
              {/* Storage that is switched off or offline reports a total of 0. */}
              {pool.totalBytes > 0 ? (
                <>
                  <p className="dash-row-meta">
                    {formatBytes(pool.usedBytes)} of {formatBytes(pool.totalBytes)} on {pool.host}
                  </p>
                  <Bar
                    value={pool.usedBytes}
                    max={pool.totalBytes}
                    label={`${pool.name} on ${pool.host} capacity used`}
                  />
                </>
              ) : (
                <p className="dash-row-meta">Size not reported, on {pool.host}</p>
              )}
            </li>
          ))}
        </ul>
      </section>
      <section className="dash-panel" aria-labelledby="panel-wan">
        <h3 id="panel-wan">WAN</h3>
        <TodoBadge needs="OPNsense adapter" id="dashboard-wan" />
        <p className="dash-empty">No data yet.</p>
      </section>
    </div>
  )
}
