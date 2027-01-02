import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getJson } from '../api/client'
import { TOP_BAR_MS } from '../api/refresh'
import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import { failing, goTo, liveHub, never } from '../test/hub'
import { answer } from '../test/session'

beforeEach(() => goTo('#/'))
afterEach(() => vi.unstubAllGlobals())

const offline = () => Promise.reject(new TypeError('Failed to fetch'))
const message = (reply: () => Response | Promise<Response>) => {
  vi.stubGlobal('fetch', vi.fn(async () => reply()))
  return getJson('/api/services').then(
    () => 'no error',
    (error: unknown) => (error as Error).message,
  )
}

describe('What an error says', () => {
  it('names the hub, not the browser, when there is no network', async () => {
    expect(await message(offline)).toBe('the hub cannot be reached; check that it is running')
  })

  it.each([500, 502, 503, 504])('says what to do after a %i without a reason', async (status) => {
    const text = await message(() => new Response('', { status, statusText: 'Internal Server Error' }))
    expect(text).toMatch(/hub .*log|hub .*running/)
  })

  it('does not show a parser error when something else than the hub answers', async () => {
    const text = await message(() => new Response('<!doctype html>', { status: 200 }))
    expect(text).toBe('the answer did not come from the hub; check the address or the proxy')
  })

  it('explains the two short answers of the hub', async () => {
    expect(await message(() => answer({ detail: 'store not open' }, 503))).toBe(
      "the hub cannot open its database; the hub's log says why",
    )
    expect(await message(() => answer({ detail: 'admin only' }, 403))).toBe('only an admin can do this')
  })

  it('leaves an aborted request an aborted request', async () => {
    const aborted = new DOMException('gone', 'AbortError')
    const controller = new AbortController()
    controller.abort()
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(aborted)))
    await expect(getJson('/api/services', controller.signal)).rejects.toBe(aborted)
  })
})

describe('Retry after an error', () => {
  it.each([
    ['#/', '/api/services', services, 'services', () => screen.findByRole('button', { name: 'DNS' })],
    ['#/', '/api/discovery', { new: [], missing: [], matched: 0, errors: [], checked_at: '' }, 'discovery', () =>
      vi.waitFor(() => expect(screen.getByText('discovery new').previousSibling?.textContent).toBe('0'))],
    ['#/', '/api/resources', { hosts: [], storage: [], wan: null, errors: [] }, 'resources', () =>
      vi.waitFor(() => expect(screen.getAllByText('No data yet.')).toHaveLength(3))],
    ['#/console', '/api/services', services, 'services', () => screen.findByRole('option', { name: 'DNS' })],
    ['#/runbooks', '/api/runbooks', { runbooks: [], errors: [] }, 'runbooks', () => screen.findByText(/^No runbooks/)],
    ['#/cases', '/api/cases?limit=200', [], 'cases', () => screen.findByText('No cases yet.')],
    ['#/settings', '/api/instances', [], 'adapter instances', () =>
      screen.findByText('No adapter instances are configured.')],
    ['#/users', '/api/users', [], 'users', () => screen.findByText('No users yet.')],
  ])('%s reads %s again', async (hash, path, body, what, loaded) => {
    const user = userEvent.setup()
    const { state, reply } = failing(body, offline)
    liveHub({ [path]: reply })
    goTo(hash)
    render(<App />)

    await user.click(await screen.findByRole('button', { name: `Retry: ${what}` }))
    await screen.findByRole('button', { name: `Retry: ${what}` })
    state.broken = false
    await user.click(screen.getByRole('button', { name: `Retry: ${what}` }))
    await loaded()
    expect(screen.queryByRole('button', { name: `Retry: ${what}` })).toBeNull()
    // The button is gone: the keyboard goes on from the page, not from the top.
    expect(document.activeElement).toBe(screen.getByRole('main'))
  })

  it('reacts to Retry on the Users page while the hub is slow', async () => {
    const user = userEvent.setup()
    let hangs = false
    liveHub({ '/api/users': () => (hangs ? never() : offline()) })
    goTo('#/users')
    render(<App />)
    const retry = await screen.findByRole('button', { name: 'Retry: users' })
    hangs = true
    await user.click(retry)
    expect(screen.queryByText(/^Could not load users/)).toBeNull()
    expect(screen.getByText('Loading users…')).toBeDefined()
    expect(document.activeElement).toBe(screen.getByRole('main'))
  })

  it('asks for the hub version again by itself', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const { state, reply } = failing(
        { status: 'ok', version: '0.1.0', mode: 'live', contract: 1 },
        offline,
      )
      liveHub({ '/api/health': reply })
      render(<App />)
      expect(await screen.findByText('Hub unreachable')).toBeDefined()
      state.broken = false
      await act(() => vi.advanceTimersByTimeAsync(5_000))
      expect(screen.getByText('Hub 0.1.0 · live mode')).toBeDefined()
      const calls = state.calls
      // And then at the pace of the top bar.
      await act(() => vi.advanceTimersByTimeAsync(TOP_BAR_MS))
      expect(state.calls).toBe(calls + 1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('says that the resources are still loading', async () => {
    liveHub({ '/api/resources': never })
    render(<App />)
    expect(await screen.findAllByText('Loading…')).toHaveLength(2)
  })
})

describe('Why a service does not answer', () => {
  it('explains the reason codes on the card, the dashboard, Settings and Discovery', async () => {
    const health = { status: 'down', reason: 'auth_failed', detail: null, checked_at: '2026-12-25T10:00:00Z' }
    liveHub({
      '/api/services': [{ ...services[0], health }],
      '/api/resources': { hosts: [], storage: [], wan: null, errors: [{ instance: 'proxmox:home', reason: 'timeout' }] },
      '/api/instances': [
        { key: 'proxmox:home', adapter: 'proxmox', adapter_name: 'Proxmox VE', instance: 'home', version: '1', category: [], capabilities: [], health },
      ],
      '/api/discovery': { new: [], missing: [], matched: 0, checked_at: '', errors: [{ instance: 'frigate:home', reason: 'unreachable: ConnectError' }] },
    })
    const first = render(<App />)
    expect((await screen.findByText(/^Reason: auth_failed/)).textContent).toContain('token or password')
    expect((await screen.findByText(/^Could not be read: proxmox:home/)).textContent).toContain('in time')
    first.unmount()

    goTo('#/settings')
    const second = render(<App />)
    expect((await screen.findByText(/auth_failed/)).textContent).toContain('token or password')
    second.unmount()

    goTo('#/discovery')
    render(<App />)
    expect((await screen.findByText(/unreachable: ConnectError/)).textContent).toContain('address')
  })
})
