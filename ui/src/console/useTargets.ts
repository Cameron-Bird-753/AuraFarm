import type { ServiceSummary, Topology } from '../api/types'
import { useApi } from '../api/useApi'

export interface Target {
  /** Unique option value: `service:<id>` or `host:<id>`. */
  value: string
  /** Name shown in the dropdown and used as the check target. */
  label: string
  group: 'Services' | 'Hosts'
}

/** Targets for a check: the inventory services and the hosts of the topology. */
export function useTargets(): { targets: Target[]; loading: boolean; error: string | null } {
  const services = useApi<ServiceSummary[]>('/api/services')
  const topology = useApi<Topology>('/api/topology')
  const targets: Target[] = []
  if (services.state === 'ready') {
    for (const service of services.data) {
      targets.push({ value: `service:${service.id}`, label: service.name, group: 'Services' })
    }
  }
  if (topology.state === 'ready') {
    for (const node of topology.data.nodes) {
      if (node.kind === 'host') {
        targets.push({ value: node.id, label: node.label, group: 'Hosts' })
      }
    }
  }
  const failed = [services, topology].find((item) => item.state === 'error')
  return {
    targets,
    loading: services.state === 'loading' || topology.state === 'loading',
    error: failed?.state === 'error' ? failed.message : null,
  }
}
