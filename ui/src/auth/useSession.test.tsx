import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { getJson } from '../api/client'
import { ADMIN, answer, withSession } from '../test/session'
import { SessionProvider, useSession } from './useSession'

let current: ReturnType<typeof useSession>

function Probe() {
  const value = useSession()
  // The tests drive the calls from outside.
  current = value
  return <p>{value.session.state}</p>
}

function show(stub: (input: unknown) => Promise<Response>, signedIn = true) {
  const fetchStub = withSession(stub, signedIn ? ADMIN : null, { setup_needed: !signedIn })
  vi.stubGlobal('fetch', fetchStub)
  render(
    <SessionProvider>
      <Probe />
    </SessionProvider>,
  )
  return fetchStub
}

const refuse = (status: number) => async () => answer({ detail: 'no' }, status)

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('SessionProvider', () => {
  it('is checking first, then reads the session once', async () => {
    const stub = show(refuse(500))
    expect(screen.getByText('checking')).toBeDefined()
    await screen.findByText('signed-in')
    expect(current.session).toEqual({ state: 'signed-in', auth: 'on', user: ADMIN })
    expect(stub).toHaveBeenCalledTimes(1)
  })

  it('knows a signed-out visitor and a hub without an admin', async () => {
    show(refuse(500), false)
    await screen.findByText('signed-out')
    expect(current.session).toEqual({ state: 'signed-out', setupNeeded: true, ended: false })
  })

  it('is down when the session cannot be read', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')))
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>,
    )
    expect(await screen.findByText('down')).toBeDefined()
  })

  it('ends the session on a 401 from any call', async () => {
    show(refuse(401))
    await screen.findByText('signed-in')
    await act(() => getJson('/api/services').catch(() => undefined))
    expect(current.session).toEqual({ state: 'signed-out', setupNeeded: false, ended: true })
  })

  it.each([403, 409, 500])('keeps the session on a %i', async (status) => {
    show(refuse(status))
    await screen.findByText('signed-in')
    await act(() => getJson('/api/services').catch(() => undefined))
    expect(screen.getByText('signed-in')).toBeDefined()
  })

  it('does not count a failed login as an ended session', async () => {
    show(refuse(401), false)
    await screen.findByText('signed-out')
    await act(() => current.signIn('robin', 'not the password').catch(() => undefined))
    expect(current.session).toMatchObject({ state: 'signed-out', ended: false })
  })

  it('ignores a late 401 to a request from before the sign-in', async () => {
    let late: (response: Response) => void = () => undefined
    show(async (input) =>
      String(input) === '/api/auth/login'
        ? answer({ user: ADMIN })
        : new Promise<Response>((resolve) => {
            late = resolve
          }),
    )
    await screen.findByText('signed-in')
    const old = getJson('/api/services').catch(() => undefined)
    await act(() => current.signIn('robin', 'a long enough one'))
    await act(async () => {
      late(answer({ detail: 'sign in' }, 401))
      await old
    })
    expect(screen.getByText('signed-in')).toBeDefined()
  })

  it('ignores a late 401 to a request from before the sign-out', async () => {
    let late: (response: Response) => void = () => undefined
    show(async (input) =>
      String(input) === '/api/auth/logout'
        ? answer({ user: null })
        : new Promise<Response>((resolve) => {
            late = resolve
          }),
    )
    await screen.findByText('signed-in')
    const old = getJson('/api/services').catch(() => undefined)
    await act(() => current.signOut())
    await act(async () => {
      late(answer({ detail: 'sign in' }, 401))
      await old
    })
    expect(current.session).toEqual({ state: 'signed-out', setupNeeded: false, ended: false })
  })

  it('ends the session once for two 401s in a row', async () => {
    show(refuse(401))
    await screen.findByText('signed-in')
    await act(() => getJson('/api/services').catch(() => undefined))
    const ended = current.session
    await act(() => getJson('/api/topology').catch(() => undefined))
    expect(current.session).toBe(ended)
  })

  it('changes nothing on a 401 while signed out', async () => {
    show(refuse(401), false)
    await screen.findByText('signed-out')
    await act(() => getJson('/api/services').catch(() => undefined))
    expect(current.session).toEqual({ state: 'signed-out', setupNeeded: true, ended: false })
  })

  it('stays signed in when the hub could not sign out', async () => {
    show(refuse(500))
    await screen.findByText('signed-in')
    await act(async () => {
      await expect(current.signOut()).rejects.toThrow('no')
    })
    expect(screen.getByText('signed-in')).toBeDefined()
  })
})
