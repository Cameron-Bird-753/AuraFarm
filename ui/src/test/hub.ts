import { vi } from 'vitest'

import type { SessionUser } from '../api/types'
import discovery from './fixtures/discovery.json'
import services from './fixtures/services.json'
import topology from './fixtures/topology.json'
import { ADMIN, answer, withSession } from './session'

/** An answer, or a function that makes one (to fail, wait, or count). */
type Reply = unknown | ((init?: RequestInit) => Response | Promise<Response>)

/** A live hub for whole-page tests: fixtures, with `replies` by path on top. */
export function liveHub(replies: Record<string, Reply> = {}, user: SessionUser | null = ADMIN) {
  const all: Record<string, Reply> = {
    '/api/health': { status: 'ok', version: '0.1.0', mode: 'live', contract: 1 },
    '/api/services': services,
    '/api/topology': topology,
    '/api/discovery': discovery,
    '/api/resources': { hosts: [], storage: [], wan: null, errors: [] },
    '/api/instances': [],
    '/api/cases?limit=200': [],
    ...replies,
  }
  const stub = withSession(async (input, init) => {
    const path = String(input)
    if (!(path in all)) {
      return answer({ detail: 'not in this test' }, 404)
    }
    const reply = all[path]
    return typeof reply === 'function' ? (reply(init) as Response) : answer(reply)
  }, user)
  vi.stubGlobal('fetch', stub)
  return stub
}

/** A reply that fails until the test says otherwise. */
export function failing(body: unknown, error: () => Response | Promise<Response>) {
  const state = { broken: true, calls: 0 }
  const reply = () => {
    state.calls += 1
    return state.broken ? error() : answer(body)
  }
  return { state, reply }
}

/** A request that never ends. */
export const never = () => new Promise<Response>(() => undefined)

export function goTo(hash: string) {
  window.history.replaceState(null, '', hash)
}
