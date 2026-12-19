import type { ServiceDetail, Topology } from '../api/types'
import { vlansOfHost } from '../dashboard/grouping'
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
  /** Why the step has no target ("not in inventory"), when target is null. */
  skipped: boolean
}

function step(id: string, title: string, target: string | null, check: CheckKind | null): RunbookStep {
  return { id, title, target, check, skipped: target === null && id !== 'client' }
}

/** The first dependency whose id or name matches `pattern`. */
function find(detail: ServiceDetail, pattern: RegExp): string | null {
  const match = detail.dependencies.find((dep) => pattern.test(`${dep.id} ${dep.name}`))
  return match === undefined ? null : match.name
}

/**
 * The nine steps for one service, from its detail (`GET /api/services/{id}`)
 * and the topology. A step with nothing in the inventory is `skipped`.
 * Matching is by name: it is a best effort on what the inventory holds.
 */
export function buildSteps(detail: ServiceDetail, topology: Topology | null): RunbookStep[] {
  const vlans = vlansOfHost(detail.host, topology)
  const gateway = find(detail, /gateway|router/i) ?? (vlans.length > 0 ? `${vlans[0]} gateway` : null)
  const entity = detail.entity ?? ''
  const container = /:(vm|lxc|ct|container)\//i.test(entity) ? detail.name : null
  return [
    step('client', 'Client', 'this client', null),
    step('gateway', 'Gateway', gateway, 'ping'),
    step('dns', 'DNS', find(detail, /dns/i), 'dns'),
    step('firewall', 'Firewall', find(detail, /firewall|opnsense|pfsense/i), 'ping'),
    step('proxy', 'Reverse proxy', find(detail, /proxy|traefik|nginx|caddy/i), 'http'),
    step('host', 'Host', detail.host, 'ping'),
    step('container', 'VM or container', container, 'ping'),
    step('app', 'App', detail.name, 'http'),
    step('storage', 'Storage', find(detail, /storage|share|nas|pool/i), 'ping'),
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
