import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { SessionUser } from '../api/types'
import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import topology from '../test/fixtures/topology.json'
import { ADMIN, answer, VIEWER, withSession } from '../test/session'

const LINE = 'Only an admin can do this'

const CASE = {
  id: 1,
  title: 'Docs unreachable',
  service: 'docs',
  status: 'open',
  symptoms: 'answers 502',
  root_cause: '',
  resolution: '',
  opened_at: '2026-12-25T10:00:00Z',
  resolved_at: null,
  checks: [],
}

function open(hash: string, user: SessionUser) {
  window.history.replaceState(null, '', hash)
  vi.stubGlobal(
    'fetch',
    withSession(async (input, init) => {
      const path = String(input)
      expect(init?.method ?? 'GET').toBe('GET')
      if (path === '/api/health') {
        return answer({ status: 'ok', version: '0.1.0', mode: 'live', contract: 1 })
      }
      if (path.startsWith('/api/cases')) {
        return answer([CASE])
      }
      if (path === '/api/topology') {
        return answer(topology)
      }
      const one = services.find((item) => path === `/api/services/${item.id}`)
      if (one !== undefined) {
        return answer({ ...one, dependencies: [] })
      }
      return path === '/api/services' ? answer(services) : answer({ detail: 'not found' }, 404)
    }, user),
  )
  render(<App />)
}

const disabled = (name: string) =>
  screen.getAllByRole('button', { name }).map((button) => (button as HTMLButtonElement).disabled)

afterEach(() => {
  vi.unstubAllGlobals()
})

describe.each([
  ['a viewer', VIEWER, true],
  ['an admin', ADMIN, false],
])('What %s can use', (_who, who, limited) => {
  /** The line is there for a viewer, once, and for nobody else. */
  const expectLine = () => expect(screen.queryAllByText(LINE)).toHaveLength(limited ? 1 : 0)

  it('has a Users link only for an admin', async () => {
    open('#/', who)
    const nav = within(await screen.findByRole('navigation', { name: 'Main' }))
    expect(nav.queryAllByRole('link', { name: 'Users and roles' })).toHaveLength(limited ? 0 : 1)
    expect(nav.getByRole('link', { name: 'Settings' })).toBeDefined()
  })

  it('reads cases, and writes them only as an admin', async () => {
    const user = userEvent.setup()
    open('#/cases', who)
    await user.click(await screen.findByText('Docs unreachable'))

    expect(screen.getByText('answers 502')).toBeDefined()
    for (const name of ['New case', 'Edit', 'Resolve']) {
      expect(disabled(name)).toEqual([limited])
    }
    expectLine()
  })

  it('runs checks in the Console only as an admin', async () => {
    open('#/console', who)
    await screen.findByRole('option', { name: 'DNS' })

    expect(disabled('DNS lookup')).toEqual([limited])
    expect(disabled('Port')).toEqual([limited])
    expect(disabled('Save as case')).toEqual([true])
    expectLine()
  })

  it('walks a runbook by hand, and runs its checks only as an admin', async () => {
    const user = userEvent.setup()
    open('#/runbooks', who)
    await screen.findByRole('option', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'Start' }))
    await user.click((await screen.findAllByRole('button', { name: 'Mark pass' }))[0])

    expect(screen.getByText('Marked pass')).toBeDefined()
    expect(disabled('Run').every(Boolean)).toBe(limited)
    expectLine()
  })
})
