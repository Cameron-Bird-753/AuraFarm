import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { AuthSession, HubUser, SessionUser } from '../api/types'
import { App } from '../app/App'
import { ADMIN, answer, expectPasswordForm, VIEWER, withSession } from '../test/session'

const USERS: HubUser[] = [
  { id: 2, username: 'kim', role: 'viewer', disabled: false, created_at: '2026-12-25T10:00:00Z' },
  { id: 3, username: 'lee', role: 'viewer', disabled: true, created_at: '2026-12-26T10:00:00Z' },
  { id: 1, username: 'robin', role: 'admin', disabled: false, created_at: '2026-12-24T10:00:00Z' },
]
const PASSWORD = 'a made-up password'

/** A hub that keeps users. `refuse` is what it answers to a write instead. */
function stubHub(user: SessionUser = ADMIN, more: Partial<AuthSession> = {}) {
  let users = USERS
  const hub = {
    /** Another admin changes a user behind the page's back. */
    change: (name: string, changes: Partial<HubUser>) => {
      users = users.map((item) => (item.username === name ? { ...item, ...changes } : item))
    },
    /** What the next readings of the list wait for. */
    slowList: Promise.resolve(),
    calls: [] as { call: string; body: unknown }[],
    refuse: null as Response | null,
    /** What a PATCH waits for before it is answered. */
    slow: Promise.resolve(),
  }
  vi.stubGlobal(
    'fetch',
    withSession(
      async (input, init) => {
        const path = String(input)
        const method = init?.method ?? 'GET'
        if (path === '/api/health') {
          return answer({ status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 })
        }
        const body: unknown = init?.body === undefined ? null : JSON.parse(String(init.body))
        hub.calls.push({ call: `${method} ${path}`, body })
        if (method === 'GET') {
          await hub.slowList
          return answer(users)
        }
        if (hub.refuse !== null) {
          return hub.refuse
        }
        if (path === '/api/auth/logout') {
          return answer({ user: null })
        }
        // Without a body: the page reads the list again instead of trusting the answer.
        if (method === 'POST') {
          const { username, role } = body as HubUser
          users = [...users, { ...USERS[0], id: 9, username, role }]
          return new Response(null, { status: 201 })
        }
        await hub.slow
        const id = Number(path.split('/').at(-1))
        users = users.map((item) => (item.id === id ? { ...item, ...(body as object) } : item))
        return new Response(null, { status: 200 })
      },
      user,
      more,
    ),
  )
  return hub
}

const writes = (hub: ReturnType<typeof stubHub>) =>
  hub.calls.filter(({ call }) => !call.startsWith('GET'))

async function row(name: string) {
  const list = await screen.findByRole('list', { name: 'Users' })
  const item = within(list).getByText(name).closest('li')
  if (item === null) {
    throw new Error(`no row for ${name}`)
  }
  return within(item)
}

beforeEach(() => window.history.replaceState(null, '', '#/users'))
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Users page', () => {
  it('lists the users of the hub', async () => {
    stubHub()
    render(<App />)

    expect((await row('kim')).getByText('viewer')).toBeDefined()
    expect((await row('lee')).getByText('disabled')).toBeDefined()
    expect((await row('robin')).getByText('you')).toBeDefined()
    expect(screen.queryByText('sample data')).toBeNull()
  })

  it('adds a user, lower-cased, and empties the form', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    render(<App />)
    await user.type(await screen.findByLabelText('Name'), 'Noa')
    expectPasswordForm(screen.getByLabelText('New password').closest('form'))
    await user.selectOptions(screen.getByLabelText('Role'), 'admin')
    await user.type(screen.getByLabelText('New password'), PASSWORD)
    await user.type(screen.getByLabelText('Repeat new password'), PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Add user' }))

    expect(await screen.findByText('Added noa as admin')).toBeDefined()
    expect(writes(hub)).toEqual([
      { call: 'POST /api/users', body: { username: 'noa', role: 'admin', password: PASSWORD } },
    ])
    expect(await screen.findByText('noa')).toBeDefined()
    for (const label of ['Name', 'New password', 'Repeat new password']) {
      expect((screen.getByLabelText(label) as HTMLInputElement).value).toBe('')
    }
  })

  it('shows a taken name as plain text and empties the password fields', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    hub.refuse = answer({ detail: '<b>kim</b> is taken' }, 409)
    render(<App />)
    await user.type(await screen.findByLabelText('Name'), 'kim')
    await user.type(screen.getByLabelText('New password'), PASSWORD)
    await user.type(screen.getByLabelText('Repeat new password'), `${PASSWORD}{Enter}`)

    const alert = await screen.findByText('User not added: <b>kim</b> is taken')
    expect(document.activeElement).toBe(alert)
    expect((screen.getByLabelText('Name') as HTMLInputElement).value).toBe('kim')
    expect((screen.getByLabelText('New password') as HTMLInputElement).value).toBe('')
    expect((screen.getByLabelText('Repeat new password') as HTMLInputElement).value).toBe('')
  })

  it('refuses a bad name without asking the hub', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    render(<App />)
    await user.type(await screen.findByLabelText('Name'), '-kim')
    await user.type(screen.getByLabelText('New password'), PASSWORD)
    await user.type(screen.getByLabelText('Repeat new password'), `${PASSWORD}{Enter}`)

    expect(screen.getByRole('alert').textContent).toContain('starts with a letter or digit')
    expect(writes(hub)).toEqual([])
  })

  it('changes a role after a confirm step', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    render(<App />)
    await user.click((await row('kim')).getByRole('button', { name: 'Make admin' }))
    expect(writes(hub)).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Yes, make admin' }))

    expect(await screen.findByText('kim is now admin')).toBeDefined()
    expect(writes(hub)).toEqual([{ call: 'PATCH /api/users/2', body: { role: 'admin' } }])
    expect(await (await row('kim')).findByText('admin')).toBeDefined()
  })

  it('disables only after a confirm step, and can enable again', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    render(<App />)
    const disable = (await row('kim')).getByRole('button', { name: 'Disable' })
    await user.click(disable)
    expect(screen.getByText(/^Disable kim\?/)).toBeDefined()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Cancel' }))
    await user.keyboard('{Escape}')
    expect(screen.queryByText(/^Disable kim\?/)).toBeNull()
    expect(document.activeElement).toBe(disable)
    expect(writes(hub)).toEqual([])

    await user.click(disable)
    await user.click(screen.getByRole('button', { name: 'Yes, disable' }))
    expect(await screen.findByText('kim is disabled')).toBeDefined()
    await user.click(await (await row('kim')).findByRole('button', { name: 'Enable' }))
    await user.click(screen.getByRole('button', { name: 'Yes, enable' }))
    expect(await screen.findByText('kim is enabled')).toBeDefined()
    expect(writes(hub)).toEqual([
      { call: 'PATCH /api/users/2', body: { disabled: true } },
      { call: 'PATCH /api/users/2', body: { disabled: false } },
    ])
  })

  it.each([
    ['Disable', 'Yes, disable', { disabled: true }],
    ['Make admin', 'Yes, make admin', { role: 'admin' }],
  ] as const)('sends what %s asked, also when the list changed meanwhile', async (label, yes, change) => {
    const user = userEvent.setup()
    const hub = stubHub()
    render(<App />)
    await user.click((await row('kim')).getByRole('button', { name: label }))
    const question = screen.getByText(/ kim .*\?|^Disable kim\?/).textContent

    // Someone else makes the same change, and another row has the list read again.
    hub.change('kim', change)
    await user.click((await row('lee')).getByRole('button', { name: 'Enable' }))
    await user.click(screen.getByRole('button', { name: 'Yes, enable' }))
    expect(
      await (await row('kim')).findByText('disabled' in change ? 'disabled' : 'admin'),
    ).toBeDefined()

    expect(screen.getByText(String(question))).toBeDefined()
    await user.click(screen.getByRole('button', { name: yes }))
    await vi.waitFor(() =>
      expect(writes(hub).at(-1)).toEqual({ call: 'PATCH /api/users/2', body: change }),
    )
  })

  it('offers the opposite right after a change, before the list is read again', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    render(<App />)
    const kim = await row('kim')
    hub.slowList = new Promise(() => undefined)
    await user.click(kim.getByRole('button', { name: 'Disable' }))
    await user.click(screen.getByRole('button', { name: 'Yes, disable' }))
    await screen.findByText('kim is disabled')
    await user.click(kim.getByRole('button', { name: 'Make admin' }))
    await user.click(screen.getByRole('button', { name: 'Yes, make admin' }))
    await screen.findByText('kim is now admin')

    expect(kim.getByRole('button', { name: 'Make viewer' })).toBeDefined()
    await user.click(kim.getByRole('button', { name: 'Enable' }))
    await user.click(screen.getByRole('button', { name: 'Yes, enable' }))
    await vi.waitFor(() => expect(writes(hub).at(-1)?.body).toEqual({ disabled: false }))
  })

  it('shows that the last admin must stay', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    hub.refuse = answer({ detail: 'the last admin must stay' }, 409)
    render(<App />)
    await user.click((await row('robin')).getByRole('button', { name: 'Disable' }))
    await user.click(screen.getByRole('button', { name: 'Yes, disable' }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toBe('Not changed: the last admin must stay')
    expect(document.activeElement).toBe(alert)
  })

  it('sets a new password and keeps none of it', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    render(<App />)
    const open = (await row('kim')).getByRole('button', { name: 'Set password' })
    await user.click(open)
    const element = screen.getByRole<HTMLFormElement>('form', { name: 'Set password: kim' })
    expectPasswordForm(element, 'kim')
    const form = within(element)
    expect(document.activeElement).toBe(form.getByLabelText('New password'))
    await user.type(form.getByLabelText('New password'), PASSWORD)
    await user.type(form.getByLabelText('Repeat new password'), `${PASSWORD}{Enter}`)

    expect(await screen.findByText('New password set for kim')).toBeDefined()
    expect(writes(hub)).toEqual([{ call: 'PATCH /api/users/2', body: { password: PASSWORD } }])
    await user.click(open)
    const again = within(screen.getByRole('form', { name: 'Set password: kim' }))
    expect((again.getByLabelText('New password') as HTMLInputElement).value).toBe('')
  })

  it.each([
    ['Add user', 'POST'],
    ['Save password', 'PATCH'],
  ])('says when to try again when %s is answered 429', async (button, method) => {
    const user = userEvent.setup()
    const hub = stubHub()
    hub.refuse = answer({ detail: 'the hub is busy' }, 429, { 'Retry-After': '2' })
    render(<App />)
    let form = within(await screen.findByRole('region', { name: 'Add user' }))
    if (method === 'PATCH') {
      await user.click((await row('kim')).getByRole('button', { name: 'Set password' }))
      form = within(screen.getByRole('form', { name: 'Set password: kim' }))
    } else {
      await user.type(form.getByLabelText('Name'), 'noa')
    }
    await user.type(form.getByLabelText('New password'), PASSWORD)
    await user.type(form.getByLabelText('Repeat new password'), PASSWORD)
    await user.click(form.getByRole('button', { name: button }))

    expect((await screen.findByRole('alert')).textContent).toBe(
      'The hub is busy. Try again in 2 seconds.',
    )
    expect(writes(hub).map(({ call }) => call.split(' ')[0])).toEqual([method])
  })

  it('tells admins what a change of their own account does to their session', async () => {
    const user = userEvent.setup()
    stubHub()
    render(<App />)
    await user.click((await row('robin')).getByRole('button', { name: 'Set password' }))
    expect(screen.getByText(/You stay signed in here/)).toBeDefined()
    await user.click((await row('robin')).getByRole('button', { name: 'Make viewer' }))
    expect(screen.getByText(/You are signed out everywhere/)).toBeDefined()
  })

  it('reads no users when a change is answered after the sign-out', async () => {
    const user = userEvent.setup()
    const hub = stubHub()
    let finish: () => void = () => undefined
    hub.slow = new Promise((resolve) => {
      finish = resolve
    })
    render(<App />)
    await user.click((await row('kim')).getByRole('button', { name: 'Disable' }))
    await user.click(screen.getByRole('button', { name: 'Yes, disable' }))
    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    await screen.findByRole('heading', { name: 'Sign in' })
    const before = hub.calls.length

    await act(async () => {
      finish()
      // Long enough for the answer and what would follow it.
      await new Promise((resolve) => setTimeout(resolve, 20))
    })
    expect(hub.calls).toHaveLength(before)
  })

  it('asks for no users when the login is off', async () => {
    const hub = stubHub({ username: 'local', role: 'admin' }, { auth: 'off' })
    render(<App />)

    expect(await screen.findByText('Login is off')).toBeDefined()
    expect(screen.getByRole('heading', { name: 'Planned roles' })).toBeDefined()
    expect(hub.calls).toEqual([])
  })

  it('shows a viewer one line and asks for no users', async () => {
    const hub = stubHub(VIEWER)
    render(<App />)

    expect(await screen.findByText('Only an admin can do this')).toBeDefined()
    expect(screen.queryByText('Add user')).toBeNull()
    expect(hub.calls).toEqual([])
  })
})
