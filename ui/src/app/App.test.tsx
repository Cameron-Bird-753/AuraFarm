import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { App } from './App'

const HEALTH = { status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 }

/** Stub `fetch` with a JSON health response; tests never touch the network. */
function stubHealth(): void {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: '',
      json: async () => HEALTH,
    }) as unknown as Response),
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('App', () => {
  it('renders the title, the Services heading and the hub status', async () => {
    stubHealth()
    render(<App />)

    expect(screen.getByRole('heading', { name: 'AuraFarm' })).toBeDefined()
    expect(screen.getByRole('heading', { name: 'Services' })).toBeDefined()
    expect(await screen.findByText('Hub 0.1.0 · demo mode')).toBeDefined()
  })

  it('reports the hub as unreachable when the health request fails', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
    )
    render(<App />)

    expect(await screen.findByText('Hub unreachable')).toBeDefined()
  })
})
