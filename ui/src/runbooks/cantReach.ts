import type { ServiceDetail, ServiceSummary, Topology } from '../api/types'
import type { CheckKind } from '../data/types'

/** The built-in runbook: a constant, available in demo and live mode. */
export const CANT_REACH = {
  id: 'cant-reach-service',
  title: "Can't reach a service",
  summary:
    'Walk the chain client, gateway, DNS, firewall, reverse proxy, host, VM or container, app, storage.',
} as const

export interface RunbookStep {
  id: string
  title: string
  /** What the step looks at, from the inventory; null when the inventory has nothing for it. */
  target: string | null
  /** The check Run uses; null for a manual step. */
  check: CheckKind | null
  /** Inventory service id the check is run on; null for a manual step. */
  service: string | null
  /** Why the step has no target ("not in inventory"), when target is null. */
  skipped: boolean
}

/** A step's target, and the inventory service a check can be run on. */
interface Found {
  name: string
  service: string | null
}

/**
 * One step. It gets a Run button only when its target is an inventory service
 * with what the check needs; otherwise it is checked by hand (ping is not built).
 */
function step(
  id: string,
  title: string,
  found: Found | null,
  check: CheckKind,
  services: readonly ServiceSummary[],
): RunbookStep {
  const service = services.find((item) => item.id === found?.service)
  const runnable =
    service !== undefined &&
    (check === 'dns' ||
      service.ports.length > 0 ||
      (check === 'http' && service.url?.startsWith('http') === true))
  return {
    id,
    title,
    target: found?.name ?? null,
    check: runnable ? check : null,
    service: runnable ? service.id : null,
    skipped: found === null && id !== 'client',
  }
}

/** Labels of the hosts that share a VLAN with `hostId` (topology `in_vlan` edges), except the host. */
function neighbourHosts(hostId: string, topology: Topology | null): string[] {
  if (topology === null) {
    return []
  }
  const vlanIds = topology.edges
    .filter((edge) => edge.kind === 'in_vlan' && edge.source === `host:${hostId}`)
    .map((edge) => edge.target)
  const neighbours = new Set(
    topology.edges
      .filter((edge) => edge.kind === 'in_vlan' && vlanIds.includes(edge.target))
      .map((edge) => edge.source),
  )
  neighbours.delete(`host:${hostId}`)
  return topology.nodes
    .filter((node) => node.kind === 'host' && neighbours.has(node.id))
    .map((node) => node.label)
}

/** The first dependency whose id or name matches `pattern`. */
function find(detail: ServiceDetail, pattern: RegExp): Found | null {
  const match = detail.dependencies.find((dep) => pattern.test(`${dep.id} ${dep.name}`))
  return match === undefined ? null : { name: match.name, service: match.id }
}

/**
 * The nine steps for one service, from its detail (`GET /api/services/{id}`),
 * the topology and the service list. A step with nothing in the inventory is
 * `skipped`. Matching is by name, on the service's dependencies and the hosts
 * in its host's VLANs: a best effort on what the inventory holds. Nothing is
 * invented.
 */
export function buildSteps(
  detail: ServiceDetail,
  topology: Topology | null,
  services: readonly ServiceSummary[],
): RunbookStep[] {
  const neighbours = neighbourHosts(detail.host, topology)
  const inVlan = (pattern: RegExp): Found | null => {
    const name = neighbours.find((item) => pattern.test(item))
    return name === undefined ? null : { name, service: null }
  }
  const router = /gateway|router/i
  const filter = /firewall|opnsense|pfsense/i
  const self: Found = { name: detail.name, service: detail.id }
  const container = /:(vm|lxc|ct|container)\//i.test(detail.entity ?? '') ? self : null
  const make = (id: string, title: string, found: Found | null, check: CheckKind) =>
    step(id, title, found, check, services)
  return [
    make('client', 'Client', { name: 'this client', service: null }, 'port'),
    make('gateway', 'Gateway', find(detail, router) ?? inVlan(router), 'port'),
    // Looks up this service's own name, which is what a client fails to resolve.
    make('dns', 'DNS', self, 'dns'),
    make('firewall', 'Firewall', find(detail, filter) ?? inVlan(filter), 'port'),
    make('proxy', 'Reverse proxy', find(detail, /proxy|traefik|nginx|caddy/i), 'http'),
    make('host', 'Host', { name: detail.host, service: detail.id }, 'port'),
    make('container', 'VM or container', container, 'port'),
    make('app', 'App', self, 'http'),
    make('storage', 'Storage', find(detail, /storage|share|nas|pool/i), 'port'),
  ]
}

export type StepMark = 'pass' | 'fail' | null

/**
 * Where the walk stands: the index of the step that may be worked on now (the
 * first step that is not passed or skipped), or `steps.length` when all are done.
 */
export function currentIndex(steps: readonly RunbookStep[], marks: Readonly<Record<string, StepMark>>): number {
  const index = steps.findIndex((item) => !item.skipped && marks[item.id] !== 'pass')
  return index === -1 ? steps.length : index
}
