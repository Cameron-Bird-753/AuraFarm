import { expect, vi } from 'vitest'

import type { AuthSession, SessionUser } from '../api/types'

export const ADMIN: SessionUser = { username: 'robin', role: 'admin' }
export const VIEWER: SessionUser = { username: 'kim', role: 'viewer' }

/** A JSON answer of the fake hub. */
export function answer(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers })
}

/**
 * The one way a test gets a session: wraps a fetch stub so that the hub answers
 * `GET /api/auth/session` with `user` (an admin unless the test says otherwise).
 * Every other call goes to the stub, which does not see the session call.
 */
export function withSession(
  stub: (input: unknown, init?: RequestInit) => Promise<Response>,
  user: SessionUser | null = ADMIN,
  more: Partial<AuthSession> = {},
) {
  const session: AuthSession = { auth: 'on', user, setup_needed: false, ...more }
  return vi.fn((input: unknown, init?: RequestInit) =>
    String(input) === '/api/auth/session' ? Promise.resolve(answer(session)) : stub(input, init),
  )
}

/**
 * A form that sends a password never puts it in the address, and names whose
 * password it is in a field that only a password manager sees.
 */
export function expectPasswordForm(form: HTMLFormElement | null, username?: string) {
  expect(form?.method).toBe('post')
  if (username !== undefined) {
    const hint = form?.querySelector<HTMLInputElement>('input[autocomplete="username"]')
    expect(hint?.value).toBe(username)
    expect(hint?.readOnly).toBe(true)
    expect(hint?.hidden).toBe(true)
  }
}
