// The only place pages get data from for features the hub cannot serve yet.
// One function per feature. In demo mode they return sample data; in live mode
// they return source 'none' and empty data, so a page shows its empty state and
// TodoBadge. When a hub endpoint exists, only the function body changes.

import { sampleCheck, sampleCheckDelay } from '../sample/checks'
import { SAMPLE_LOGS } from '../sample/logs'
import {
  SAMPLE_CASES,
  SAMPLE_CHAT,
  SAMPLE_RUNBOOKS,
  SAMPLE_STATUS_TILES,
  SAMPLE_USERS,
} from '../sample/misc'
import { SAMPLE_RESOURCES } from '../sample/resources'
import type {
  CaseRecord,
  ChatMessage,
  CheckKind,
  CheckResult,
  DataResult,
  HubMode,
  LogLine,
  Resources,
  Runbook,
  StatusTile,
  UserRecord,
} from './types'

function sample<T>(mode: HubMode, data: T, empty: T): DataResult<T> {
  return mode === 'demo' ? { source: 'sample', data } : { source: 'none', data: empty }
}

/** Host resource metrics. Will call `GET /api/resources`. */
export async function getResources(mode: HubMode): Promise<DataResult<Resources>> {
  return sample(mode, SAMPLE_RESOURCES, { hosts: [], pools: [], wan: null })
}

/**
 * Run one diagnostic check. Will call `POST /api/checks`. In demo mode it
 * resolves after 300 to 900 ms with a result that is the same every time for
 * the same (kind, target).
 */
export async function runCheck(
  mode: HubMode,
  kind: CheckKind,
  target: string,
): Promise<DataResult<CheckResult | null>> {
  if (mode !== 'demo') {
    return { source: 'none', data: null }
  }
  await new Promise<void>((resolve) => setTimeout(resolve, sampleCheckDelay(kind, target)))
  return { source: 'sample', data: sampleCheck(kind, target) }
}

/** Log lines, newest first. Will call `GET /api/logs` (roadmap Phase 3). */
export async function getLogs(mode: HubMode): Promise<DataResult<LogLine[]>> {
  const newestFirst = [...SAMPLE_LOGS].sort((a, b) => b.time.localeCompare(a.time))
  return sample(mode, newestFirst, [])
}

/** Runbook list (without the built-in one). Will call `GET /api/runbooks`. */
export async function getRunbooks(mode: HubMode): Promise<DataResult<Runbook[]>> {
  return sample(mode, [...SAMPLE_RUNBOOKS], [])
}

/** Cases. Will call `GET /api/cases`. */
export async function getCases(mode: HubMode): Promise<DataResult<CaseRecord[]>> {
  return sample(mode, [...SAMPLE_CASES], [])
}

/** Users with their role. Will call `GET /api/users` (needs auth and RBAC). */
export async function getUsers(mode: HubMode): Promise<DataResult<UserRecord[]>> {
  return sample(mode, [...SAMPLE_USERS], [])
}

/** Public status tiles: which services are public. Will call `GET /api/status-tiles`. */
export async function getStatusTiles(mode: HubMode): Promise<DataResult<StatusTile[]>> {
  return sample(mode, [...SAMPLE_STATUS_TILES], [])
}

/** The example chat exchange. Will be replaced by `POST /api/chat` (LLM provider and hub MCP). */
export async function getChatExample(mode: HubMode): Promise<DataResult<ChatMessage[]>> {
  return sample(mode, [...SAMPLE_CHAT], [])
}
