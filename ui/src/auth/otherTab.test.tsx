import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getJson } from '../api/client'
import type { SessionUser } from '../api/types'
import { App } from '../app/App'
import { TOP_BAR_MS } from '../api/refresh'
import { VERIFY_MS } from './useSession'
import { goTo, liveHub, never } from '../test/hub'
import { ADMIN, answer, VIEWER } from '../test/session'

beforeEach(() => goTo('#/users'))
afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

/** A hub whose cookie can be given to somebody else, as another tab does it. */
function show(user: SessionUser | null = ADMIN) {
  const hub = {
    user,
    down: false,
    hangs: false,
    wait: null as Promise<void> | null,
    asked: 0,
    automatic: [] as boolean[],
    signals: [] as (AbortSignal | null | undefined)[],
    login: (): Response | Promise<Response> => answer({ detail: 'wrong name or password' }, 401),
  }
  const pages = liveHub({
    '/api/users': () => (hub.user?.role === 'admin' ? answer([{ id: 1, ...ADMIN, disabled: false, created_at: '' }]) : answer({ detail: 'admin only' }, 403)),
  })
  vi.stubGlobal(
    'fetch',
    vi.fn((input: unknown, init?: RequestInit) => {
      if (hub.down) {
        return Promise.reject(new TypeError('offline'))
      }
      if (String(input) === '/api/auth/login') {
        return Promise.resolve(hub.login())
      }
      if (String(input) === '/api/auth/session') {
        hub.asked += 1
        hub.signals.push(init?.signal)
        hub.automatic.push('X-AuraFarm-Automatic' in (init?.headers ?? {}))
        if (hub.hangs) {
          return never()
        }
      }
      return String(input) === '/api/auth/session'
        ? Promise.resolve(hub.wait).then(() =>
            answer({ auth: 'on', user: hub.user, setup_needed: false }),
          )
        : pages(input, init)
    }),
  )
  render(<App />)
  return hub
}

const focusWindow = () => act(async () => void window.dispatchEvent(new Event('focus')))

describe('Somebody else signed in from another tab', () => {
  it('shows that user, and nothing of the one before, when the tab is used again', async () => {
    const hub = show()
    await screen.findByRole('button', { name: 'Disable' })
    hub.user = VIEWER
    await focusWindow()
    expect(await screen.findByText('kim')).toBeDefined()
    expect(screen.queryByText('robin')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Disable' })).toBeNull()
    expect(screen.getByText('Only an admin can do this')).toBeDefined()
  })

  it('notices it when the hub says "admin only"', async () => {
    const hub = show()
    await screen.findByRole('button', { name: 'Disable' })
    hub.user = VIEWER
    await act(() => getJson('/api/users').catch(() => undefined))
    expect(await screen.findByText('kim')).toBeDefined()
  })

  it('notices it without a focus within about a minute, but not in a hidden tab', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    goTo('#/settings')
    const hub = show()
    await screen.findByText('robin')
    hub.user = VIEWER
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    await act(() => vi.advanceTimersByTimeAsync(2 * VERIFY_MS))
    expect(hub.asked).toBe(1)
    hidden.mockRestore()
    await act(async () => void document.dispatchEvent(new Event('visibilitychange')))
    expect(await screen.findByText('kim')).toBeDefined()
    hub.user = ADMIN
    await act(() => vi.advanceTimersByTimeAsync(VERIFY_MS + TOP_BAR_MS))
    expect(screen.getByText('robin')).toBeDefined()
    expect(screen.queryByText('kim')).toBeNull()
    expect(hub.automatic).toEqual([false, true, true])
  })

  it('goes to the login page after a sign-out in another tab', async () => {
    const hub = show()
    await screen.findByRole('button', { name: 'Disable' })
    hub.user = null
    await focusWindow()
    expect(await screen.findByText('You were signed out')).toBeDefined()
  })

  it('changes nothing when it is the same user or the hub does not answer', async () => {
    const hub = show()
    const button = await screen.findByRole('button', { name: 'Disable' })
    await focusWindow()
    hub.down = true
    await focusWindow()
    expect(screen.getByRole('button', { name: 'Disable' })).toBe(button)
  })

  it('is not stopped by a check that hangs', async () => {
    const hub = show()
    await screen.findByRole('button', { name: 'Disable' })
    hub.hangs = true
    await focusWindow()
    hub.hangs = false
    hub.user = VIEWER
    await focusWindow()
    expect(await screen.findByText('kim')).toBeDefined()
    expect(hub.signals[1]?.aborted).toBe(true)
  })

  it('gives up a check after 10 s and keeps the user', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const hub = show()
    await screen.findByRole('button', { name: 'Disable' })
    hub.hangs = true
    await focusWindow()
    await act(() => vi.advanceTimersByTimeAsync(10_000))
    expect(hub.signals[1]?.aborted).toBe(true)
    expect(screen.getByRole('button', { name: 'Disable' })).toBeDefined()
  })
})

describe('A signed-out tab', () => {
  it('follows a sign-in from another tab when it is used again', async () => {
    const hub = show(null)
    await screen.findByLabelText('Name')
    await focusWindow()
    expect(screen.getByLabelText('Name')).toBeDefined()
    hub.user = ADMIN
    await focusWindow()
    expect(await screen.findByRole('button', { name: 'Sign out' })).toBeDefined()
    expect(screen.queryByLabelText('Password')).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('main'))
  })

  it('leaves somebody alone who is typing, also when the answer comes late', async () => {
    const user = userEvent.setup()
    const hub = show(null)
    const name = await screen.findByLabelText('Name')
    hub.user = ADMIN
    let late: () => void = () => undefined
    hub.wait = new Promise((resolve) => (late = resolve))
    await focusWindow()
    await user.type(name, 'k')
    await act(async () => late())
    expect(screen.getByLabelText('Name')).toBe(name)
    await focusWindow()
    expect(screen.getByLabelText('Name')).toBe(name)
    expect(hub.asked).toBe(2)
    await user.clear(name)
    await focusWindow()
    expect(await screen.findByRole('button', { name: 'Sign out' })).toBeDefined()
  })

  it('does not interfere with a sign-in that is running', async () => {
    const user = userEvent.setup()
    const hub = show(null)
    let finish: (response: Response) => void = () => undefined
    hub.login = () => new Promise((resolve) => (finish = resolve))
    await user.type(await screen.findByLabelText('Name'), 'kim')
    await user.type(screen.getByLabelText('Password'), 'made-up')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    hub.user = ADMIN
    await focusWindow()
    expect(screen.queryByText('robin')).toBeNull()
    await act(async () => finish(answer({ user: VIEWER })))
    expect(await screen.findByText('kim')).toBeDefined()
  })
})
