import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import type { AuthSession, SessionUser } from '../api/types'
import { ADMIN, answer, expectPasswordForm, VIEWER, withSession } from '../test/session'

/** A hub at Settings. `writes` answers the POST calls; their bodies are returned. */
function stubHub(
  writes: (path: string) => Response | Promise<Response>,
  user: SessionUser = ADMIN,
  more: Partial<AuthSession> = {},
) {
  const sent: { path: string; body: unknown }[] = []
  vi.stubGlobal(
    'fetch',
    withSession(
      async (input, init) => {
        const path = String(input)
        if (init?.method === 'POST') {
          sent.push({ path, body: JSON.parse(String(init.body)) })
          return writes(path)
        }
        return path === '/api/health'
          ? answer({ status: 'ok', version: '0.1.0', mode: 'live', contract: 1 })
          : answer([])
      },
      user,
      more,
    ),
  )
  return sent
}

const OLD = 'an old made-up one'
const NEW = 'a new made-up one'

async function fill(user: ReturnType<typeof userEvent.setup>, next = NEW, repeat = next) {
  await user.type(await screen.findByLabelText('Current password'), OLD)
  await user.type(screen.getByLabelText('New password'), next)
  await user.type(screen.getByLabelText('Repeat new password'), repeat)
  await user.click(screen.getByRole('button', { name: 'Change password' }))
}

const values = () =>
  ['Current password', 'New password', 'Repeat new password'].map(
    (label) => (screen.getByLabelText(label) as HTMLInputElement).value,
  )

beforeEach(() => window.history.replaceState(null, '', '#/settings'))
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Top bar', () => {
  it.each([ADMIN, VIEWER])('shows the name and role of $username', async (who) => {
    stubHub(() => answer({}), who)
    render(<App />)

    expect(await screen.findByText(who.username)).toBeDefined()
    expect(screen.getByText(who.role)).toBeDefined()
    expect(screen.queryByText('login off')).toBeNull()
  })

  it('signs out to the login page, without the note', async () => {
    const user = userEvent.setup()
    const sent = stubHub(() => answer({ user: null }))
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeDefined()
    expect(sent).toEqual([{ path: '/api/auth/logout', body: {} }])
    expect(screen.queryByText('You were signed out')).toBeNull()
  })

  it('says when signing out failed', async () => {
    const user = userEvent.setup()
    stubHub(() => Promise.reject(new TypeError('offline')))
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))

    expect(await screen.findByText('Could not sign out: the hub cannot be reached')).toBeDefined()
    expect((screen.getByRole('button', { name: 'Sign out' }) as HTMLButtonElement).disabled).toBe(
      false,
    )
  })

  it('has a pill, no Sign out and no Change password when the login is off', async () => {
    stubHub(() => answer({}), { username: 'local', role: 'admin' }, { auth: 'off' })
    render(<App />)

    expect(await screen.findByText('login off')).toBeDefined()
    expect(screen.queryByRole('button', { name: 'Sign out' })).toBeNull()
    expect(screen.queryByText('local')).toBeNull()
    expect(screen.queryByText('Change password')).toBeNull()
  })
})

describe('Change password', () => {
  it('sends the current and the new password, says so and clears the fields', async () => {
    const user = userEvent.setup()
    // The contract does not say what the answer holds, so the page must not need it.
    const sent = stubHub(() => new Response(null, { status: 200 }))
    render(<App />)
    await fill(user)

    expect((await screen.findByText('Password changed')).getAttribute('role')).toBe('status')
    expect(sent).toEqual([{ path: '/api/auth/password', body: { current: OLD, new: NEW } }])
    expect(values()).toEqual(['', '', ''])
  })

  it.each([
    [403, 'wrong password', 'Password not changed: wrong password'],
    [429, 'too many failed tries', 'Too many failed tries. Try again in 2 minutes.'],
    [429, 'the hub is busy', 'The hub is busy. Try again in 2 minutes.'],
  ])('shows a refusal (%i), keeps the session and clears the fields', async (status, detail, text) => {
    const user = userEvent.setup()
    stubHub(() => answer({ detail }, status, { 'Retry-After': '120' }))
    render(<App />)
    await fill(user)

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toBe(text)
    expect(document.activeElement).toBe(alert)
    expect(values()).toEqual(['', '', ''])
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeDefined()
  })

  it('checks the length and the repeat before it sends', async () => {
    const user = userEvent.setup()
    const sent = stubHub(() => answer({}))
    render(<App />)

    await fill(user, 'too short')
    expect(screen.getByRole('alert').textContent).toContain('12 to 128 characters')
    await user.clear(screen.getByLabelText('New password'))
    await user.clear(screen.getByLabelText('Repeat new password'))
    await fill(user, NEW, `${NEW}x`)
    expect(screen.getByRole('alert').textContent).toContain('not the same')
    expect(sent).toEqual([])
  })

  it('has the autocomplete values a password manager needs', async () => {
    stubHub(() => answer({}))
    render(<App />)

    const field = await screen.findByLabelText('Current password')
    expect(field.getAttribute('autocomplete')).toBe('current-password')
    expectPasswordForm(field.closest('form'), ADMIN.username)
    for (const label of ['New password', 'Repeat new password']) {
      expect(screen.getByLabelText(label).getAttribute('autocomplete')).toBe('new-password')
    }
  })
})
