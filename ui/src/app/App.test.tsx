import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ServiceDetail, ServiceSummary } from '../api/types'
import { App } from './App'

const HEALTH = { status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 }

const SERVICES: ServiceSummary[] = [
  {
    id: 'dns',
    name: 'DNS',
    host: 'pve1',
    category: 'network',
    url: null,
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

function stubApi(): void {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: unknown) => {
      const path = String(input)
      if (path === '/api/health') {
        return jsonResponse(HEALTH)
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
  it('renders the title, the Services heading, the hub status and the services page', async () => {
    stubApi()
    render(<App />)

    expect(screen.getByRole('heading', { name: 'AuraFarm' })).toBeDefined()
    expect(screen.getByRole('heading', { name: 'Services' })).toBeDefined()
    expect(await screen.findByText('Hub 0.1.0 · demo mode')).toBeDefined()
    expect(await screen.findByText('DNS')).toBeDefined()
  })

  it('reports the hub as unreachable when the health request fails', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: unknown) => {
        if (String(input) === '/api/health') {
          throw new TypeError('Failed to fetch')
        }
        return jsonResponse([])
      }),
    )
    render(<App />)

    expect(await screen.findByText('Hub unreachable')).toBeDefined()
    expect(await screen.findByText('No services in the inventory')).toBeDefined()
  })

  it('shows the Topology page at #/topology', () => {
    stubApi()
    window.history.replaceState(null, '', '#/topology')

    render(<App />)

    expect(screen.getByRole('heading', { name: 'Topology' })).toBeDefined()
    expect(screen.getByRole('link', { name: 'Topology' }).getAttribute('aria-current')).toBe('page')
  })

  it('shows the Discovery page at #/discovery', async () => {
    stubApi()
    window.history.replaceState(null, '', '#/discovery')

    render(<App />)

    expect(screen.getByRole('heading', { name: 'Discovery' })).toBeDefined()
    expect(
      await screen.findByText('Proposals only: the inventory YAML is never changed by the hub.'),
    ).toBeDefined()
    expect(screen.getByRole('link', { name: 'Discovery' }).getAttribute('aria-current')).toBe('page')
  })

  it('shows the Services page for an unknown hash and marks it current', async () => {
    stubApi()
    window.history.replaceState(null, '', '#/not-a-page')

    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Services' })).toBeDefined()
    expect(screen.getByRole('link', { name: 'Services' }).getAttribute('aria-current')).toBe('page')
    expect(screen.getByRole('link', { name: 'Topology' }).getAttribute('aria-current')).toBeNull()
  })

  it('switches pages when a nav link is clicked', async () => {
    const user = userEvent.setup()
    stubApi()

    render(<App />)

    await user.click(screen.getByRole('link', { name: 'Topology' }))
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
})
