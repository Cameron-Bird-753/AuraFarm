import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ServiceDetail, ServiceSummary } from '../api/types'
import { App } from './App'
import { liveHub } from '../test/hub'
import { withSession } from '../test/session'

const HEALTH = { status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 }

const SERVICES: ServiceSummary[] = [
  {
    id: 'dns',
    name: 'DNS',
    host: 'pve1',
    category: 'network',
    url: null,
    ports: [53],
    entity: 'demo:pve1:vm/101',
    health: {
      status: 'up',
      reason: null,
      detail: null,
      checked_at: '2026-12-06T00:00:00+00:00',
    },
  },
]

/** A fetch stub that answers the hub, services and service detail endpoints. */
function jsonResponse(body: unknown): Response {
  return {
    ok: true,
    status: 200,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function stubApi(health: unknown = HEALTH): void {
  vi.stubGlobal(
    'fetch',
    withSession(async (input: unknown) => {
      const path = String(input)
      if (path === '/api/health') {
        return jsonResponse(health)
      }
      if (path === '/api/services') {
        return jsonResponse(SERVICES)
      }
      if (path === '/api/services/dns') {
        return jsonResponse({ ...SERVICES[0], dependencies: [] } satisfies ServiceDetail)
      }
      if (path === '/api/topology') {
        return jsonResponse({ nodes: [], edges: [] })
      }
      if (path === '/api/discovery') {
        return jsonResponse({
          new: [],
          missing: [],
          matched: 0,
          errors: [],
          checked_at: '2026-12-06T00:00:00+00:00',
        })
      }
      throw new TypeError(`unexpected fetch: ${path}`)
    }),
  )
}

beforeEach(() => {
  window.history.replaceState(null, '', '/')
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('App', () => {
  it('renders the title, the Dashboard heading, the hub status and the mode pill', async () => {
    stubApi()
    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeDefined()
    expect(screen.getByRole('heading', { name: 'AuraFarm' })).toBeDefined()
    expect(await screen.findByText('Hub 0.1.0 · demo mode')).toBeDefined()
    expect(screen.getByText('DEMO')).toBeDefined()
    // Only a sign-in moves the focus, not a page that opens signed in.
    expect(document.activeElement).toBe(document.body)
    expect(screen.queryByText('LIVE')).toBeNull()
  })

  it('asks /api/health once for the top bar and all pages', async () => {
    // Every request is answered: one without an answer makes the top bar ask again.
    liveHub({ '/api/health': HEALTH })
    render(<App />)

    await screen.findByText('Hub 0.1.0 · demo mode')
    const calls = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls
    expect(calls.filter((call) => String(call[0]) === '/api/health')).toHaveLength(1)
  })

  it('shows a LIVE pill for a live hub', async () => {
    stubApi({ ...HEALTH, mode: 'live' })
    render(<App />)

    expect(await screen.findByText('LIVE')).toBeDefined()
    expect(screen.queryByText('DEMO')).toBeNull()
  })

  it('reports the hub as unreachable when the health request fails', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: unknown) => {
        throw new TypeError(`Failed to fetch ${String(input)}`)
      }),
    )
    render(<App />)

    expect(await screen.findByText('Hub unreachable')).toBeDefined()
    expect(screen.queryByText('DEMO')).toBeNull()
    expect(screen.queryByText('LIVE')).toBeNull()
  })

  it('shows the Topology page at #/topology', async () => {
    stubApi()
    window.history.replaceState(null, '', '#/topology')

    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Topology' })).toBeDefined()
    expect(screen.getByRole('link', { name: 'Topology' }).getAttribute('aria-current')).toBe('page')
  })

  it('shows the Discovery page at #/discovery', async () => {
    stubApi()
    window.history.replaceState(null, '', '#/discovery')

    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Discovery' })).toBeDefined()
    expect(
      await screen.findByText('Proposals only: the inventory YAML is never changed by the hub.'),
    ).toBeDefined()
    expect(screen.getByRole('link', { name: 'Discovery' }).getAttribute('aria-current')).toBe('page')
  })

  it('shows the Services page at #/services', async () => {
    stubApi()
    window.history.replaceState(null, '', '#/services')

    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Services' })).toBeDefined()
    expect(await screen.findByText('DNS')).toBeDefined()
    expect(screen.getByRole('link', { name: 'Services' }).getAttribute('aria-current')).toBe('page')
  })

  it('shows the Dashboard for an unknown hash and marks it current', async () => {
    stubApi()
    window.history.replaceState(null, '', '#/not-a-page')

    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeDefined()
    expect(screen.getByRole('link', { name: 'Dashboard' }).getAttribute('aria-current')).toBe('page')
    expect(screen.getByRole('link', { name: 'Topology' }).getAttribute('aria-current')).toBeNull()
  })

  it('has a Main nav with every group and a link for every page', async () => {
    stubApi()
    render(<App />)

    const nav = await screen.findByRole('navigation', { name: 'Main' })
    for (const group of ['Overview', 'Troubleshoot', 'Admin', 'Public']) {
      expect(within(nav).getByText(group)).toBeDefined()
    }
    for (const name of [
      'Dashboard',
      'Services',
      'Topology',
      'Discovery',
      'Console',
      'Runbooks',
      'Logs',
      'Cases',
      'Users and roles',
      'Settings',
      'Status page',
    ]) {
      expect(within(nav).getByRole('link', { name })).toBeDefined()
    }
  })

  it.each([
    ['#/console', 'Console'],
    ['#/runbooks', 'Runbooks'],
    ['#/logs', 'Logs'],
    ['#/cases', 'Cases'],
    ['#/users', 'Users and roles'],
    ['#/settings', 'Settings'],
  ])('shows the %s page', async (hash, heading) => {
    stubApi()
    window.history.replaceState(null, '', hash)

    render(<App />)

    expect(await screen.findByRole('heading', { name: heading })).toBeDefined()
    expect(screen.getByRole('link', { name: heading }).getAttribute('aria-current')).toBe('page')
  })

  it('shows the Status page without the sidebar', async () => {
    stubApi()
    window.history.replaceState(null, '', '#/status')

    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Status' })).toBeDefined()
    expect(screen.queryByRole('navigation', { name: 'Main' })).toBeNull()
  })

  it('lists the Not built yet table on Settings', async () => {
    stubApi()
    window.history.replaceState(null, '', '#/settings')

    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Not built yet' })).toBeDefined()
    expect(screen.getAllByText('raw sockets or a subprocess').length).toBeGreaterThan(0)
  })

  it('switches pages when a nav link is clicked', async () => {
    const user = userEvent.setup()
    stubApi()

    render(<App />)

    await user.click(await screen.findByRole('link', { name: 'Topology' }))
    expect(await screen.findByRole('heading', { name: 'Topology' })).toBeDefined()
    expect(window.location.hash).toBe('#/topology')

    await user.click(screen.getByRole('link', { name: 'Discovery' }))
    expect(await screen.findByRole('heading', { name: 'Discovery' })).toBeDefined()
    expect(
      await screen.findByText('Proposals only: the inventory YAML is never changed by the hub.'),
    ).toBeDefined()

    await user.click(screen.getByRole('link', { name: 'Services' }))
    expect(await screen.findByRole('heading', { name: 'Services' })).toBeDefined()
    expect(await screen.findByText('DNS')).toBeDefined()
  })

  it('opens the service detail panel for #/service/dns', async () => {
    stubApi()
    window.history.replaceState(null, '', '#/service/dns')

    render(<App />)

    expect(await screen.findByText('No dependencies recorded')).toBeDefined()
    expect(screen.getAllByText('DNS').length).toBeGreaterThan(0)
    expect(screen.getByRole('link', { name: 'Services' }).getAttribute('aria-current')).toBe('page')
  })

  it('links the Dashboard to #/ and Services to #/services', async () => {
    stubApi()
    render(<App />)

    const dashboard = await screen.findByRole('link', { name: 'Dashboard' })
    expect(dashboard.getAttribute('href')).toBe('#/')
    expect(screen.getByRole('link', { name: 'Services' }).getAttribute('href')).toBe('#/services')
  })
})
