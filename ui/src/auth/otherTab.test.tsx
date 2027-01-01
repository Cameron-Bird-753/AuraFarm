import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getJson } from '../api/client'
import type { SessionUser } from '../api/types'
import { App } from '../app/App'
import { goTo, liveHub } from '../test/hub'
import { ADMIN, answer, VIEWER } from '../test/session'

beforeEach(() => goTo('#/users'))
afterEach(() => vi.unstubAllGlobals())

/** A hub whose cookie can be given to somebody else, as another tab does it. */
function show() {
  const hub = { user: ADMIN as SessionUser | null, down: false }
  const pages = liveHub({
    '/api/users': () => (hub.user?.role === 'admin' ? answer([{ id: 1, ...ADMIN, disabled: false, created_at: '' }]) : answer({ detail: 'admin only' }, 403)),
  })
  vi.stubGlobal(
    'fetch',
    vi.fn((input: unknown, init?: RequestInit) => {
      if (hub.down) {
        return Promise.reject(new TypeError('offline'))
      }
      return String(input) === '/api/auth/session'
        ? Promise.resolve(answer({ auth: 'on', user: hub.user, setup_needed: false }))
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
})
