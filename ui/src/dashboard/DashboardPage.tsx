import { useEffect, useRef, useState } from 'react'

import type { Discovery, ServiceSummary, Topology } from '../api/types'
import { PAGE_MS } from '../api/refresh'
import { useApi } from '../api/useApi'
import { LabSetup } from '../app/LabSetup'
import { LoadError } from '../app/LoadError'
import { OldData } from '../app/OldData'
import { TodoBadge } from '../app/TodoBadge'
import { useHubState } from '../data/useHubMode'
import { healthKey, type HealthKey } from '../services/HealthBadge'
import { ServiceCard } from '../services/ServiceCard'
import { groupServices, PINNED, type Grouping, type ServiceGroup } from './grouping'
import { usePins } from './pins'
import { ResourcePanels } from './ResourcePanels'
import './dashboard.css'

const HEALTH_ORDER: readonly HealthKey[] = ['up', 'degraded', 'down', 'unknown']

const GROUPINGS: readonly { value: Grouping; label: string }[] = [
  { value: 'host', label: 'Host' },
  { value: 'vlan', label: 'VLAN' },
  { value: 'category', label: 'Category' },
]

function openService(serviceId: string) {
  window.location.hash = `#/service/${encodeURIComponent(serviceId)}`
}

function Summary({
  services,
  discovery,
}: {
  services: ServiceSummary[]
  discovery: Discovery | null
}) {
  const hub = useHubState()
  const counts: Record<HealthKey, number> = { up: 0, degraded: 0, down: 0, unknown: 0 }
  for (const service of services) {
    counts[healthKey(service.health?.status ?? null)] += 1
  }
  const mode = (hub.state !== 'checking' && hub.health?.mode) || 'unknown'
  return (
    <ul className="dash-summary" aria-label="Summary">
      {HEALTH_ORDER.map((key) => (
        <li key={key} className="dash-stat" data-health={key}>
          <span className="dash-stat-number">{counts[key]}</span>
          <span className="dash-stat-label">{key}</span>
        </li>
      ))}
      <li className="dash-stat">
        <span className="dash-stat-number">{discovery === null ? '–' : discovery.new.length}</span>
        <span className="dash-stat-label">discovery new</span>
      </li>
      <li className="dash-stat">
        <span className="dash-stat-number">
          {discovery === null ? '–' : discovery.missing.length}
        </span>
        <span className="dash-stat-label">discovery missing</span>
      </li>
      <li className="dash-stat">
        <span className="dash-stat-number">{mode}</span>
        <span className="dash-stat-label">hub mode</span>
      </li>
    </ul>
  )
}

/**
 * The dashboard: a summary row, service cards grouped by host, VLAN or
 * category with pins first, and the resource panels.
 */
export function DashboardPage() {
  const services = useApi<ServiceSummary[]>('/api/services', PAGE_MS)
  const topology = useApi<Topology>('/api/topology', PAGE_MS)
  const discovery = useApi<Discovery>('/api/discovery', PAGE_MS)
  const [grouping, setGrouping] = useState<Grouping>('host')
  const { pins, isPinned, toggle } = usePins()
  // A pinned card moves to another group, where its button is a new one.
  const pressedPin = useRef<string | null>(null)
  useEffect(() => {
    // Only the render of the toggle itself may move the focus.
    pressedPin.current = null
  })

  const topologyData = topology.state === 'ready' ? topology.data : null
  const discoveryData = discovery.state === 'ready' ? discovery.data : null

  // Without the topology every service would be listed under "No VLAN".
  const needsTopology = grouping === 'vlan' && topologyData === null
  let groups: ServiceGroup[] = []
  if (services.state === 'ready') {
    const pinned = services.data.filter((service) => pins.includes(service.id))
    const rest = services.data.filter((service) => !pins.includes(service.id))
    groups = needsTopology ? [] : groupServices(rest, grouping, topologyData)
    if (pinned.length > 0) {
      const sorted = [...pinned].sort((left, right) => left.name.localeCompare(right.name))
      groups = [{ name: PINNED, services: sorted }, ...groups]
    }
  }

  return (
    <div className="dash">
      <LabSetup empty={services.state === 'ready' && services.data.length === 0} />
      <OldData
        of={[services, topology, discovery].map((item) => (item.state === 'ready' ? item.old : null))}
      />
      {services.state === 'ready' && <Summary services={services.data} discovery={discoveryData} />}
      {discovery.state === 'error' && (
        <LoadError what="discovery" message={discovery.message} onRetry={discovery.retry} />
      )}
      {discoveryData !== null && discoveryData.errors.length > 0 && (
        <p className="dash-empty dash-failed">
          Discovery is incomplete: {discoveryData.errors.map((item) => item.instance).join(', ')} could
          not be read.
        </p>
      )}
      <div className="dash-toolbar">
        <div role="group" aria-label="Group by" className="dash-switch">
          {GROUPINGS.map((option) => (
            <button
              key={option.value}
              type="button"
              aria-pressed={grouping === option.value}
              onClick={() => setGrouping(option.value)}
            >
              {option.label}
            </button>
          ))}
        </div>
        <button type="button" disabled>
          Edit layout
        </button>{' '}
        <TodoBadge needs="server-side layouts" id="dashboard-layout" />
      </div>

      {services.state === 'loading' && <p className="dash-empty">Loading services…</p>}
      {services.state === 'error' && (
        <LoadError what="services" message={services.message} onRetry={services.retry} />
      )}
      {services.state === 'ready' && services.data.length === 0 && (
        <p className="dash-empty">No services in the inventory</p>
      )}
      {needsTopology && topology.state === 'loading' && <p className="dash-empty">Loading VLANs…</p>}
      {needsTopology && topology.state === 'error' && (
        <LoadError what="VLANs" message={topology.message} onRetry={topology.retry} />
      )}
      {groups.map((group) => (
        <section className="dash-group" key={group.name}>
          <h3 className="dash-group-title">{group.name}</h3>
          <ul className="dash-cards">
            {group.services.map((service) => (
              <li key={service.id}>
                <ServiceCard
                  service={service}
                  onOpen={openService}
                  actions={
                    <button
                      type="button"
                      className="pin-toggle"
                      ref={(button) => {
                        if (button !== null && pressedPin.current === service.id) {
                          pressedPin.current = null
                          button.focus()
                        }
                      }}
                      aria-pressed={isPinned(service.id)}
                      aria-label={`${isPinned(service.id) ? 'Unpin' : 'Pin'} ${service.name}`}
                      onClick={() => {
                        pressedPin.current = service.id
                        toggle(service.id)
                      }}
                    >
                      {isPinned(service.id) ? '★' : '☆'}
                    </button>
                  }
                />
              </li>
            ))}
          </ul>
        </section>
      ))}

      <ResourcePanels />
    </div>
  )
}
