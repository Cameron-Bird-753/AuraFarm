import type { ServiceSummary, Topology } from '../api/types'

export type Grouping = 'host' | 'vlan' | 'category'

export interface ServiceGroup {
  name: string
  services: ServiceSummary[]
}

/** Group name for a service whose host is in no VLAN. */
export const NO_VLAN = 'No VLAN'

/** Group name of the pinned services. */
export const PINNED = 'Pinned'

function byName(left: { name: string }, right: { name: string }): number {
  return left.name.localeCompare(right.name)
}

/**
 * The VLAN labels of a host, from the topology: `in_vlan` edges go from
 * `host:<id>` to `vlan:<id>`. Empty when the topology is missing or the host
 * is in no VLAN.
 */
export function vlansOfHost(hostId: string, topology: Topology | null): string[] {
  if (topology === null) {
    return []
  }
  const labels = new Map(topology.nodes.map((node) => [node.id, node.label]))
  return topology.edges
    .filter((edge) => edge.kind === 'in_vlan' && edge.source === `host:${hostId}`)
    .map((edge) => labels.get(edge.target) ?? edge.target.replace(/^vlan:/, ''))
}

/**
 * Group services by host, category or VLAN. A service appears under every VLAN
 * its host is in, or under "No VLAN". Groups and their services are sorted by
 * name; "No VLAN" comes last.
 */
export function groupServices(
  services: ServiceSummary[],
  grouping: Grouping,
  topology: Topology | null,
): ServiceGroup[] {
  const groups = new Map<string, ServiceSummary[]>()
  function add(name: string, service: ServiceSummary) {
    const existing = groups.get(name)
    if (existing === undefined) {
      groups.set(name, [service])
    } else {
      existing.push(service)
    }
  }
  for (const service of services) {
    if (grouping === 'vlan') {
      const vlans = vlansOfHost(service.host, topology)
      for (const name of vlans.length > 0 ? vlans : [NO_VLAN]) {
        add(name, service)
      }
    } else {
      add(service[grouping], service)
    }
  }
  return [...groups.entries()]
    .map(([name, items]) => ({ name, services: [...items].sort(byName) }))
    .sort((left, right) => {
      if (left.name === NO_VLAN || right.name === NO_VLAN) {
        return left.name === NO_VLAN ? 1 : -1
      }
      return byName(left, right)
    })
}
