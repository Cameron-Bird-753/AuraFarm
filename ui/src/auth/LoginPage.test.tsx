import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import { ADMIN, answer, expectPasswordForm, withSession } from '../test/session'

const PASSWORD = 'a made-up password'

interface Hub {
  /** Every call but the session one, as "METHOD path". */
  calls: string[]
  /** What the login answers. */
  login: () => Response | Promise<Response>
  /** What every other protected call answers; null is the normal answer. */
  refuse: Response | null
}

/** A hub that nobody is signed in to, until `login` says so. */
function stubHub(setupNeeded = false): Hub {
  const hub: Hub = { calls: [], login: () => answer({ user: ADMIN }), refuse: null }
  vi.stubGlobal(
    'fetch',
    withSession(
      async (input, init) => {
        const path = String(input)
        hub.calls.push(`${init?.method ?? 'GET'} ${path}`)
        if (path === '/api/health') {
          return answer({ status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 })
        }
        if (path === '/api/status') {
          return answer({ services: [] })
        }
        if (path === '/api/auth/login') {
          expect(JSON.parse(String(init?.body))).toEqual({ username: 'robin', password: PASSWORD })
          return hub.login()
        }
        if (hub.refuse !== null) {
          return hub.refuse.clone()
        }
        return path === '/api/services' ? answer(services) : answer({ detail: 'not found' }, 404)
      },
      null,
      { setup_needed: setupNeeded },
    ),
  )
  return hub
}

function go(hash: string) {
  window.history.replaceState(null, '', hash)
}

async function signIn(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByLabelText('Name'), 'robin')
  await user.type(screen.getByLabelText('Password'), PASSWORD)
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
}

beforeEach(() => go('#/'))
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Login page', () => {
  it.each(['#/', '#/services', '#/service/dns', '#/cases', '#/users', '#/settings', '#/nonsense'])(
    'stands in front of %s and asks for no page data',
    async (hash) => {
      const hub = stubHub()
      go(hash)
      render(<App />)

      expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeDefined()
      expect(screen.queryByRole('navigation')).toBeNull()
      expect(hub.calls).toEqual(['GET /api/health'])
      expect(screen.queryByText('No admin yet')).toBeNull()
    },
  )

  it('does not show while the session is being checked', async () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(() => undefined)))
    render(<App />)

    expect(screen.getByText('Checking sign-in...')).toBeDefined()
    expect(screen.queryByLabelText('Password')).toBeNull()
    expect(screen.queryByRole('navigation')).toBeNull()
  })

  it('has labelled fields for a password manager, and the focus in the first', async () => {
    stubHub()
    render(<App />)

    const name = await screen.findByLabelText('Name')
    const password = screen.getByLabelText('Password')
    expect(name.getAttribute('autocomplete')).toBe('username')
    expectPasswordForm(password.closest('form'))
    expect(name.hasAttribute('aria-describedby')).toBe(false)
    expect(password.getAttribute('autocomplete')).toBe('current-password')
    expect(password.getAttribute('type')).toBe('password')
    expect(document.activeElement).toBe(name)
  })

  it('shows the page of the current hash after signing in, and stores nothing', async () => {
    const store = vi.spyOn(Storage.prototype, 'setItem')
    const user = userEvent.setup()
    stubHub()
    go('#/cases')
    render(<App />)
    await signIn(user)

    expect(await screen.findByRole('heading', { name: 'Cases' })).toBeDefined()
    expect(document.activeElement).toBe(screen.getByRole('main'))
    expect(window.location.hash).toBe('#/cases')
    expect(store).not.toHaveBeenCalled()
    expect(localStorage).toHaveLength(0)
    expect(sessionStorage).toHaveLength(0)
    store.mockRestore()
  })

  it('disables the button while sending', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    hub.login = () => new Promise<Response>(() => undefined)
    render(<App />)
    await signIn(user)

    const button = screen.getByRole('button', { name: 'Signing in…' }) as HTMLButtonElement
    expect(button.disabled).toBe(true)
    await user.type(screen.getByLabelText('Password'), '{Enter}')
    expect(hub.calls.filter((call) => call === 'POST /api/auth/login')).toHaveLength(1)
  })

  it('shows one focused alert after a failure and clears the password', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    hub.login = () => answer({ detail: 'wrong name or password' }, 401)
    render(<App />)
    await signIn(user)

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toBe('Could not sign in: wrong name or password')
    expect(document.activeElement).toBe(alert)
    expect((screen.getByLabelText('Password') as HTMLInputElement).value).toBe('')
    expect((screen.getByLabelText('Name') as HTMLInputElement).value).toBe('robin')
    expect(screen.queryByText('You were signed out')).toBeNull()

    hub.login = () => answer({ user: ADMIN })
    await user.type(screen.getByLabelText('Password'), `${PASSWORD}{Enter}`)
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeDefined()
  })

  it.each([
    ['1', 'in 1 second.'],
    ['40', 'in 40 seconds.'],
    ['60', 'in 1 minute.'],
    ['601', 'in 11 minutes.'],
    [null, 'in a few minutes.'],
  ])('says when to try again after a 429 (Retry-After %s)', async (seconds, text) => {
    const user = userEvent.setup()
    const hub = stubHub()
    hub.login = () =>
      answer({ detail: 'too many failed tries' }, 429, seconds === null ? {} : { 'Retry-After': seconds })
    render(<App />)
    await signIn(user)

    expect((await screen.findByRole('alert')).textContent).toBe(`Too many failed tries. Try again ${text}`)
  })

  it('says when the hub cannot be reached', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    hub.login = () => Promise.reject(new TypeError('Failed to fetch'))
    render(<App />)
    await signIn(user)

    expect((await screen.findByRole('alert')).textContent).toBe(
      'Could not sign in: the hub cannot be reached',
    )
  })

  it('shows the command that makes the first admin', async () => {
    stubHub(true)
    render(<App />)

    const command = await screen.findByLabelText('Command that makes the first admin')
    expect(command.textContent).toBe('python -m aurafarm_hub user add <name> --role admin')
    // Each word is one piece that the style keeps on one line.
    expect([...command.querySelectorAll('span')].map((word) => word.textContent)).toContain('--role')
    expect(screen.getByText(/on the hub's machine/).textContent).toContain('PYTHONPATH')
  })

  it('comes back with a note when the hub ends the session, and not on a 403', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    render(<App />)
    await signIn(user)
    await screen.findByRole('heading', { name: 'Dashboard' })

    hub.refuse = answer({ detail: 'not from here' }, 403)
    await user.click(screen.getByRole('link', { name: 'Cases' }))
    expect(await screen.findByText('Could not load cases: not from here')).toBeDefined()

    hub.refuse = answer({ detail: 'sign in' }, 401)
    await user.click(screen.getByRole('link', { name: 'Topology' }))
    const note = await screen.findByText('You were signed out')
    const name = screen.getByLabelText('Name')
    expect(document.activeElement).toBe(name)
    expect(name.getAttribute('aria-describedby')).toBe(note.id)
    expect(note.id).not.toBe('')
    expect(screen.getByLabelText('Password')).toBeDefined()
    expect(screen.queryByRole('navigation')).toBeNull()
  })

  it('leaves the status page open, without asking for services', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    go('#/status')
    render(<App />)

    expect(await screen.findByText('Sign in to see service status')).toBeDefined()
    expect(screen.queryByText('sample data')).toBeNull()
    expect(hub.calls.sort()).toEqual(['GET /api/health', 'GET /api/status'])

    await user.click(screen.getByRole('link', { name: 'Go to sign in' }))
    expect(await screen.findByLabelText('Password')).toBeDefined()
  })
})
