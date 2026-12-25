import { TodoBadge } from '../app/TodoBadge'
import { getResources } from '../data'
import { useFeatureData } from '../data/useFeatureData'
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

/**
 * Resource panels: host CPU and RAM, storage pools, WAN. Sample data in demo
 * mode; in live mode an empty state (there is no /api/resources yet).
 */
export function ResourcePanels() {
  const { result, error } = useFeatureData(getResources)
  const resources = result?.data
  const empty = result !== null && result.source === 'none'
  const message = error !== null ? `Could not load resources: ${error}` : empty ? 'No data yet.' : null

  return (
    <div className="dash-panels">
      <section className="dash-panel" aria-labelledby="panel-hosts">
        <h3 id="panel-hosts">Host CPU and RAM</h3>
        <TodoBadge needs="/api/resources" id="dashboard-resources" />
        {message !== null && <p className="dash-empty">{message}</p>}
        <ul className="dash-list">
          {resources?.hosts.map((host) => (
            <li key={host.id}>
              <p className="dash-row-title">{host.name}</p>
              <p className="dash-row-meta">CPU {host.cpuPct}%</p>
              <Bar value={host.cpuPct} max={100} label={`${host.name} CPU`} />
              <p className="dash-row-meta">
                RAM {host.ramUsedGb} of {host.ramTotalGb} GB
              </p>
              <Bar value={host.ramUsedGb} max={host.ramTotalGb} label={`${host.name} RAM`} />
              <Sparkline values={host.cpuHistory} label={`${host.name} CPU, last 24 samples`} />
            </li>
          ))}
        </ul>
      </section>
      <section className="dash-panel" aria-labelledby="panel-pools">
        <h3 id="panel-pools">Storage pools</h3>
        <TodoBadge needs="/api/resources" id="dashboard-resources" />
        {message !== null && <p className="dash-empty">{message}</p>}
        <ul className="dash-list">
          {resources?.pools.map((pool) => (
            <li key={pool.id}>
              <p className="dash-row-title">
                {pool.name} <span className="dash-health" data-health={pool.health}>{pool.health}</span>
              </p>
              <p className="dash-row-meta">
                {pool.usedTb} of {pool.totalTb} TB on {pool.host}
              </p>
              <Bar value={pool.usedTb} max={pool.totalTb} label={`${pool.name} capacity used`} />
            </li>
          ))}
        </ul>
      </section>
      <section className="dash-panel" aria-labelledby="panel-wan">
        <h3 id="panel-wan">WAN</h3>
        <TodoBadge needs="/api/resources" id="dashboard-resources" />
        {message !== null && <p className="dash-empty">{message}</p>}
        {resources?.wan != null && (
          <div>
            <p className="dash-row-title">
              WAN <span className="dash-health" data-health={resources.wan.status}>{resources.wan.status}</span>
            </p>
            <p className="dash-row-meta">
              In {resources.wan.inMbps} Mbit/s · Out {resources.wan.outMbps} Mbit/s
            </p>
            <Sparkline values={resources.wan.inHistory} label="WAN inbound, last 24 samples" />
          </div>
        )}
      </section>
    </div>
  )
}
