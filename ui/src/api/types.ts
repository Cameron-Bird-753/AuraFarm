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
  /** Ports the inventory lists for the service. */
  ports: number[]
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

/** One entity an adapter found that no inventory item names. */
export interface DiscoveryEntity {
  id: string
  kind: string
  name: string
  instance: string
}

/** One inventory item whose entity an answering instance did not report. */
export interface DiscoveryMissing {
  item: string
  entity: string
}

/** One discover-capable instance that failed to answer. */
export interface DiscoveryError {
  instance: string
  reason: string
}

/** `GET /api/discovery`: proposals only; the hub never changes the YAML. */
export interface Discovery {
  new: DiscoveryEntity[]
  missing: DiscoveryMissing[]
  matched: number
  errors: DiscoveryError[]
  checked_at: string
}

/** `GET /api/instances`: one configured adapter instance. */
export interface AdapterInstance {
  key: string
  adapter: string
  adapter_name: string
  instance: string
  version: string
  category: string[]
  capabilities: string[]
  health: { status: HealthStatus; reason: string | null; checked_at: string }
}

/** One entry of `GET /api/status`, which needs no login. */
export interface PublicService {
  /** The name an admin chose for the public page. */
  name: string
  status: 'up' | 'down' | 'unknown'
}

/** `GET /api/resources` */
export interface HubResources {
  hosts: {
    id: string
    name: string
    instance: string
    cpu_pct: number
    memory_used_bytes: number | null
    memory_total_bytes: number | null
    cpu_history: number[]
  }[]
  storage: { id: string; name: string; host: string; used_bytes: number; total_bytes: number }[]
  wan: null
  errors: { instance: string; reason: string }[]
}

/** The two roles of the hub's login (docs/architecture/auth-spec.md section 1). */
export type UserRole = 'admin' | 'viewer'

/** Who is signed in, as `/api/auth/session` and the login answer it. */
export interface SessionUser {
  username: string
  role: UserRole
}

/** One entry of `GET /api/users`. */
export interface HubUser extends SessionUser {
  id: number
  disabled: boolean
  created_at: string
}

/** `GET /api/auth/session` */
export interface AuthSession {
  auth: 'on' | 'off'
  user: SessionUser | null
  /** True while the hub has no enabled admin. */
  setup_needed: boolean
}
