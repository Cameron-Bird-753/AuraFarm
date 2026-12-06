import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ServiceSummary } from '../api/types'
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

/** A fetch stub that answers the hub and services endpoints; tests never touch the network. */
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
      throw new TypeError(`unexpected fetch: ${path}`)
    }),
  )
}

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
})
