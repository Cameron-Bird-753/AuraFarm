// The only place pages get data from for the features added after the first
// views. One function per feature. A feature the hub serves calls it and returns
// source 'hub'. For the others, demo mode returns sample data and live mode
// returns source 'none' and empty data, so a page shows its empty state and
// TodoBadge.

import { getJson, send, sendJson } from '../api/client'
import type { AdapterInstance, HubResources, HubUser, PublicService, UserRole } from '../api/types'

import { SAMPLE_LOGS } from '../sample/logs'
import { SAMPLE_CHAT } from '../sample/misc'
import type {
  CaseFields,
  CaseQuery,
  CaseRecord,
  ChatMessage,
  CheckKind,
  CheckResult,
  DataResult,
  HubMode,
  LogLine,
  Resources,
  RunbookRun,
} from './types'

function sample<T>(mode: HubMode, data: T, empty: T): DataResult<T> {
  return mode === 'demo' ? { source: 'sample', data } : { source: 'none', data: empty }
}

/** Configured adapter instances, from `GET /api/instances`. */
export async function getInstances(
  _mode: HubMode,
  signal?: AbortSignal,
): Promise<DataResult<AdapterInstance[]>> {
  return { source: 'hub', data: await getJson<AdapterInstance[]>('/api/instances', signal) }
}

/** Host and storage use, from `GET /api/resources`. */
export async function getResources(
  _mode: HubMode,
  signal?: AbortSignal,
): Promise<DataResult<Resources>> {
  const body = await getJson<HubResources>('/api/resources', signal)
  return {
    source: 'hub',
    data: {
      hosts: body.hosts.map((host) => ({
        id: host.id,
        name: host.name,
        instance: host.instance,
        cpuPct: host.cpu_pct,
        ramUsedBytes: host.memory_used_bytes,
        ramTotalBytes: host.memory_total_bytes,
        cpuHistory: host.cpu_history,
      })),
      pools: body.storage.map((pool) => ({
        id: pool.id,
        name: pool.name,
        host: pool.host,
        usedBytes: pool.used_bytes,
        totalBytes: pool.total_bytes,
      })),
      wan: body.wan,
      errors: body.errors,
    },
  }
}

/**
 * Run one diagnostic check with `POST /api/checks`. The target is an inventory
 * service: the hub takes the address from the inventory.
 */
export async function runCheck(
  service: string,
  kind: CheckKind,
  port?: number,
): Promise<DataResult<CheckResult>> {
  const body = await sendJson<Omit<CheckResult, 'durationMs'> & { duration_ms: number }>(
    'POST',
    '/api/checks',
    { kind, service, ...(port === undefined ? {} : { port }) },
  )
  return {
    source: 'hub',
    data: {
      kind: body.kind,
      service: body.service,
      port: body.port,
      outcome: body.outcome,
      detail: body.detail,
      durationMs: body.duration_ms,
    },
  }
}

/** Log lines, newest first. Will call `GET /api/logs` (roadmap Phase 3). */
export async function getLogs(mode: HubMode): Promise<DataResult<LogLine[]>> {
  const newestFirst = [...SAMPLE_LOGS].sort((a, b) => b.time.localeCompare(a.time))
  return sample(mode, newestFirst, [])
}

/**
 * Run a runbook for an inventory service with `POST /api/runbooks/{id}/run`:
 * all of it, from one step on (`start`), or one step only (`step`).
 */
export function runRunbook(
  id: string,
  body: { service: string; start?: string; step?: string },
  signal?: AbortSignal,
): Promise<RunbookRun> {
  return sendJson<RunbookRun>('POST', `/api/runbooks/${encodeURIComponent(id)}/run`, body, signal)
}

/** Cases, newest first, from `GET /api/cases`. */
export async function getCases(
  query: CaseQuery,
  signal?: AbortSignal,
): Promise<DataResult<CaseRecord[]>> {
  const params = new URLSearchParams({ limit: '200' })
  if (query.text.trim() !== '') {
    params.set('q', query.text.trim())
  }
  if (query.status !== '') {
    params.set('status', query.status)
  }
  return { source: 'hub', data: await getJson<CaseRecord[]>(`/api/cases?${params}`, signal) }
}

/** One case as it is now, from `GET /api/cases/{id}`. */
export function getCase(id: number): Promise<CaseRecord> {
  return getJson<CaseRecord>(`/api/cases/${id}`)
}

/** Open a case with `POST /api/cases`. */
export function createCase(fields: Partial<CaseFields>): Promise<CaseRecord> {
  return sendJson<CaseRecord>('POST', '/api/cases', fields)
}

/** Change a case with `PATCH /api/cases/{id}`. */
export function updateCase(id: number, changes: Partial<CaseFields>): Promise<CaseRecord> {
  return sendJson<CaseRecord>('PATCH', `/api/cases/${id}`, changes)
}

/** The hub's users by name, from `GET /api/users` (admin only). */
export function getUsers(signal?: AbortSignal): Promise<HubUser[]> {
  return getJson<HubUser[]>('/api/users', signal)
}

/** Add a user with `POST /api/users`. */
export async function createUser(user: {
  username: string
  role: UserRole
  password: string
}): Promise<void> {
  await send('POST', '/api/users', user)
}

/** Change a user with `PATCH /api/users/{id}`. */
export async function updateUser(
  id: number,
  changes: { role?: UserRole; disabled?: boolean; password?: string },
): Promise<void> {
  await send('PATCH', `/api/users/${id}`, changes)
}

/** The services an admin made public, from `GET /api/status` (no login needed). */
export async function getPublicStatus(signal?: AbortSignal): Promise<PublicService[]> {
  return (await getJson<{ services: PublicService[] }>('/api/status', signal)).services
}

/** The example chat exchange. Needs an LLM provider and hub MCP. */
export async function getChatExample(mode: HubMode): Promise<DataResult<ChatMessage[]>> {
  return sample(mode, [...SAMPLE_CHAT], [])
}
