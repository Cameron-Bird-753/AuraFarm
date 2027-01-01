import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { AuthSession } from '../api/types'
import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import { ADMIN, answer, VIEWER } from '../test/session'
import { RETRY_MS } from './useSession'

/** A hub that is down until the test sets `session`. */
function stubHub() {
  const hub = { session: null as AuthSession | null, calls: [] as string[] }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: unknown) => {
      const path = String(input)
      hub.calls.push(path)
      if (hub.session === null) {
        throw new TypeError('offline')
      }
      if (path === '/api/auth/session') {
        return answer(hub.session)
      }
      if (path === '/api/health') {
        return answer({ status: 'ok', version: '0.1.0', mode: 'live', contract: 1 })
      }
      if (hub.session.user === null) {
        return answer({ detail: 'sign in' }, 401)
      }
      return answer(path === '/api/services' ? services : [])
    }),
  )
  return hub
}

const asked = (hub: ReturnType<typeof stubHub>) =>
  hub.calls.filter((path) => path === '/api/auth/session').length
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const newCase = () => screen.getByRole('button', { name: 'New case' }) as HTMLButtonElement

beforeEach(() => {
  vi.useFakeTimers()
  window.history.replaceState(null, '', '#/cases')
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('A hub that does not answer at first', () => {
  it.each([
    ['a viewer', VIEWER, true],
    ['an admin', ADMIN, false],
  ])('blocks writing, and lets %s in when it is back', async (_who, user, limited) => {
    const hub = stubHub()
    render(<App />)
    await wait(0)
    // In the top bar and at the controls.
    expect(screen.getAllByText('Hub unreachable')).toHaveLength(2)
    expect(newCase().disabled).toBe(true)
    expect(screen.queryByText('Only an admin can do this')).toBeNull()

    hub.session = { auth: 'on', user, setup_needed: false }
    await wait(RETRY_MS)
    expect(screen.getByText(user.username)).toBeDefined()
    expect(screen.queryByText('Hub unreachable')).toBeNull()
    expect(screen.getByText('Hub 0.1.0 · live mode')).toBeDefined()
    expect(screen.getByText('No cases yet.')).toBeDefined()
    expect(newCase().disabled).toBe(limited)
    expect(screen.queryAllByText('Only an admin can do this')).toHaveLength(limited ? 1 : 0)
  })

  it('shows a first visitor the first-admin command after a 401, not the signed-out note', async () => {
    const hub = stubHub()
    window.history.replaceState(null, '', '#/status')
    render(<App />)
    await wait(0)
    // The hub comes back between two readings, and the next page asks it for data.
    hub.session = { auth: 'on', user: null, setup_needed: true }
    window.history.replaceState(null, '', '#/cases')
    fireEvent(window, new Event('hashchange'))
    await wait(0)

    expect(screen.getByText('No admin yet')).toBeDefined()
    expect(screen.queryByText('You were signed out')).toBeNull()
  })

  it('asks every RETRY_MS and on focus, one request at a time, and then only on focus', async () => {
    const hub = stubHub()
    render(<App />)
    await wait(0)
    expect(asked(hub)).toBe(1)
    await wait(RETRY_MS - 1)
    expect(asked(hub)).toBe(1)
    await wait(1)
    expect(asked(hub)).toBe(2)

    fireEvent.focus(window)
    fireEvent.focus(window)
    expect(asked(hub)).toBe(3)
    await wait(RETRY_MS)
    expect(asked(hub)).toBe(4)

    hub.session = { auth: 'on', user: ADMIN, setup_needed: false }
    await wait(RETRY_MS)
    fireEvent.focus(window)
    await wait(3 * RETRY_MS)
    expect(asked(hub)).toBe(6)
  })

  it('stops asking when it is unmounted', async () => {
    const hub = stubHub()
    const { unmount } = render(<App />)
    await wait(0)
    unmount()
    fireEvent.focus(window)
    await wait(3 * RETRY_MS)
    expect(asked(hub)).toBe(1)
  })

  it('asks for no users on the Users page', async () => {
    const hub = stubHub()
    window.history.replaceState(null, '', '#/users')
    render(<App />)
    await wait(0)

    expect(screen.getAllByText('Hub unreachable')).toHaveLength(2)
    expect(screen.queryByText('Add user')).toBeNull()
    expect(hub.calls).not.toContain('/api/users')
  })
})

describe('A hub without its database', () => {
  /** Health answers, everything else is `status`. */
  function refuseAll(status: number, detail: string) {
    const stub = vi.fn(async (input: unknown) =>
      String(input) === '/api/health'
        ? answer({ status: 'ok', version: '0.1.0', mode: 'live', contract: 1 })
        : answer({ detail }, status),
    )
    vi.stubGlobal('fetch', stub)
    return stub
  }

  it.each(['#/cases', '#/status'])('says so at %s in place of the app, and goes on', async (hash) => {
    const stub = refuseAll(503, 'login is unavailable')
    window.history.replaceState(null, '', hash)
    render(<App />)
    await wait(0)
    expect(screen.getByRole('heading', { name: 'Login is unavailable' })).toBeDefined()
    expect(screen.queryByText('Hub unreachable')).toBeNull()
    expect(screen.queryByRole('navigation')).toBeNull()
    expect(screen.queryByLabelText('Password')).toBeNull()
    expect(stub.mock.calls.map(([input]) => input).sort()).toEqual([
      '/api/auth/session',
      '/api/health',
    ])

    window.history.replaceState(null, '', '#/cases')
    fireEvent(window, new Event('hashchange'))
    const hub = stubHub()
    hub.session = { auth: 'on', user: null, setup_needed: false }
    await wait(RETRY_MS)
    expect(screen.getByLabelText('Password')).toBeDefined()
  })

  it('takes a 503 of a proxy for a hub that is down', async () => {
    refuseAll(503, 'no upstream')
    render(<App />)
    await wait(0)
    expect(screen.queryByText('Login is unavailable')).toBeNull()
    expect(screen.getByText('Hub unreachable')).toBeDefined()
  })

  it('has read the health again when a hub that was down comes back without it', async () => {
    stubHub()
    render(<App />)
    await wait(0)
    refuseAll(503, 'login is unavailable')
    await wait(RETRY_MS)
    expect(screen.getByText('Login is unavailable')).toBeDefined()
    const hub = stubHub()
    hub.session = { auth: 'on', user: ADMIN, setup_needed: false }
    await wait(RETRY_MS)
    expect(screen.getByText('Hub 0.1.0 · live mode')).toBeDefined()
  })
})
