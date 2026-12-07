// Types mirroring the hub API in docs/architecture/hub-foundation-spec.md
// sections 1 and 5. Field names and nullability follow the JSON the hub sends.

/** Health of an adapter instance, as reported by the SDK. */
export type HealthStatus = 'up' | 'degraded' | 'down'

/** `GET /api/health` */
export interface HubHealth {
  status: 'ok'
  version: string
  mode: string
  contract: number
}

/** Health block of a service; `null` when the service has no entity. */
export interface ServiceHealth {
  status: HealthStatus
  reason: string | null
  detail: string | null
  checked_at: string
}

/** One entry of `GET /api/services`. */
export interface ServiceSummary {
  id: string
  name: string
  host: string
  category: string
  url: string | null
  entity: string | null
  health: ServiceHealth | null
}

/** One entry of a service's `dependencies`. */
export interface ServiceDependency {
  id: string
  name: string
  health_status: HealthStatus | null
}

/** `GET /api/services/{id}`: a summary plus its dependencies. */
export interface ServiceDetail extends ServiceSummary {
  dependencies: ServiceDependency[]
}

/** One recorded health change of an instance, as in `health_events`. */
export interface HealthEvent {
  status: HealthStatus
  reason: string | null
  detail: string | null
  checked_at: string
}

/** `GET /api/services/{id}/history`: the owning instance and recent events. */
export interface ServiceHistory {
  service: string
  instance: string | null
  events: HealthEvent[]
}

export interface TopologyNode {
  id: string
  kind: 'vlan' | 'host' | 'service'
  label: string
  status: HealthStatus | 'unknown'
}

export interface TopologyEdge {
  source: string
  target: string
  kind: 'in_vlan' | 'runs_on' | 'depends_on'
}

/** `GET /api/topology` */
export interface Topology {
  nodes: TopologyNode[]
  edges: TopologyEdge[]
}
