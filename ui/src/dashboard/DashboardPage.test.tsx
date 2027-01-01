import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import discovery from '../test/fixtures/discovery.json'
import services from '../test/fixtures/services.json'
import topology from '../test/fixtures/topology.json'
import { withSession } from '../test/session'
import { PINS_KEY } from './pins'
import { Sparkline } from './Sparkline'

function jsonResponse(body: unknown): Response {
  return { ok: true, status: 200, statusText: '', json: async () => body } as unknown as Response
}

function stubApi(mode: 'demo' | 'live', overrides: Record<string, unknown> = {}): void {
  const answers: Record<string, unknown> = {
    '/api/health': { status: 'ok', version: '0.1.0', mode, contract: 1 },
    '/api/services': services,
    '/api/topology': topology,
    '/api/discovery': discovery,
    ...overrides,
  }
  vi.stubGlobal(
    'fetch',
    withSession(async (input: unknown) => {
      const path = String(input)
      if (path in answers) {
        return jsonResponse(answers[path])
      }
      throw new TypeError(`unexpected fetch: ${path}`)
    }),
  )
}

beforeEach(() => {
  window.localStorage.clear()
  window.history.replaceState(null, '', '#/')
})

afterEach(() => {
  window.localStorage.clear()
  vi.unstubAllGlobals()
})

describe('Dashboard summary', () => {
  it('counts services by health, discovery and the hub mode', async () => {
    stubApi('demo')
    render(<App />)

    const summary = await screen.findByRole('list', { name: 'Summary' })
    const stat = (label: string) =>
      within(summary).getByText(label).parentElement?.querySelector('.dash-stat-number')?.textContent
    expect(stat('up')).toBe('4')
    expect(stat('degraded')).toBe('1')
    expect(stat('down')).toBe('1')
    expect(stat('unknown')).toBe('1')
    expect(stat('discovery new')).toBe('3')
    expect(stat('discovery missing')).toBe('1')
    await within(summary).findByText('demo')
  })

  it('shows an error when services cannot be loaded', async () => {
    vi.stubGlobal(
      'fetch',
      withSession(async (input: unknown) => {
        if (String(input) === '/api/health') {
          return jsonResponse({ status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 })
        }
        throw new TypeError('Failed to fetch')
      }),
    )
    render(<App />)
    expect(await screen.findByText(/^Could not load services:/)).toBeDefined()
  })
})

describe('Dashboard groups', () => {
  it('groups by host by default and switches to category and VLAN', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    expect(await screen.findByRole('heading', { name: 'pve1' })).toBeDefined()
    expect(screen.getByRole('button', { name: 'Host' }).getAttribute('aria-pressed')).toBe('true')

    await user.click(screen.getByRole('button', { name: 'Category' }))
    expect(screen.getByRole('heading', { name: 'network' })).toBeDefined()

    await user.click(screen.getByRole('button', { name: 'VLAN' }))
    expect(screen.getByRole('heading', { name: 'Users' })).toBeDefined()
    expect(screen.getByRole('heading', { name: 'Guests' })).toBeDefined()
  })

  it('opens a service from its card', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await user.click(await screen.findByRole('button', { name: 'DNS' }))
    expect(window.location.hash).toBe('#/service/dns')
  })
})

describe('Dashboard pins', () => {
  it('pins a service, shows it first and stores only its id', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await user.click(await screen.findByRole('button', { name: 'Pin Docs' }))

    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(headings[0]).toBe('Pinned')
    expect(JSON.parse(window.localStorage.getItem(PINS_KEY) ?? 'null')).toEqual(['docs'])
    expect(screen.getAllByRole('button', { name: 'Docs' })).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: 'Unpin Docs' }))
    expect(screen.queryByRole('heading', { name: 'Pinned' })).toBeNull()
    expect(JSON.parse(window.localStorage.getItem(PINS_KEY) ?? 'null')).toEqual([])
  })

  it('reads stored pins and ignores bad storage', async () => {
    window.localStorage.setItem(PINS_KEY, JSON.stringify(['dns', 7]))
    stubApi('demo')
    const { unmount } = render(<App />)
    expect(await screen.findByRole('heading', { name: 'Pinned' })).toBeDefined()
    unmount()

    window.localStorage.setItem(PINS_KEY, '{not json')
    render(<App />)
    await screen.findByRole('heading', { name: 'pve1' })
    expect(screen.queryByRole('heading', { name: 'Pinned' })).toBeNull()
  })
})

describe('Dashboard resource panels', () => {
  const resources = {
    hosts: [
      {
        id: 'pve1',
        name: 'pve1',
        instance: 'demo:pve1',
        cpu_pct: 18,
        memory_used_bytes: 9 * 1024 ** 3,
        memory_total_bytes: 16 * 1024 ** 3,
        cpu_history: [10, 20, 18],
      },
    ],
    storage: [{ id: 'a', name: 'tank', host: 'truenas', used_bytes: 1024 ** 4, total_bytes: 4 * 1024 ** 4 }],
    wan: null,
    errors: [{ instance: 'demo:pve2', reason: 'timeout' }],
  }

  it('shows hub resources in both modes, keeping a TODO for the WAN only', async () => {
    for (const mode of ['demo', 'live'] as const) {
      stubApi(mode, { '/api/resources': resources })
      const { unmount } = render(<App />)

      expect(await screen.findByText('RAM 9 GiB of 16 GiB')).toBeDefined()
      expect(screen.getByText('1 TiB of 4 TiB on truenas')).toBeDefined()
      // Above the panels, not inside one: storage is missing too.
      expect(screen.getByText(/^Could not be read: demo:pve2: timeout/).closest('section.dash-panel')).toBeNull()
      expect(screen.getByRole('img', { name: 'pve1 CPU, recent samples' })).toBeDefined()
      expect(screen.getByText('TODO: needs OPNsense adapter')).toBeDefined()
      expect(screen.queryByText('sample data')).toBeNull()
      unmount()
      vi.unstubAllGlobals()
    }
  })

  it('tells same-named hosts of two instances apart and hides unknown RAM', async () => {
    const host = {
      id: 'pve',
      name: 'pve',
      cpu_pct: 1,
      memory_used_bytes: null,
      memory_total_bytes: null,
      cpu_history: [],
    }
    const hosts = [
      { ...host, instance: 'proxmox:a' },
      { ...host, instance: 'proxmox:b' },
    ]
    stubApi('live', { '/api/resources': { ...resources, hosts } })
    render(<App />)

    expect(await screen.findByText('pve (proxmox:a)')).toBeDefined()
    expect(screen.getByText('pve (proxmox:b)')).toBeDefined()
    expect(screen.queryByText(/^RAM /)).toBeNull()
  })

  it('says when the resources cannot be loaded', async () => {
    stubApi('live')
    render(<App />)

    expect(await screen.findByText(/^Could not load resources:/)).toBeDefined()
    expect(screen.getAllByText('Not loaded.')).toHaveLength(2)
  })

  it('says when there is no data', async () => {
    stubApi('live', { '/api/resources': { hosts: [], storage: [], wan: null, errors: [] } })
    render(<App />)

    await screen.findByRole('heading', { name: 'pve1' })
    await vi.waitFor(() => expect(screen.getAllByText('No data yet.')).toHaveLength(3))
  })
})

describe('Dashboard layout', () => {
  it('has a disabled Edit layout button with its badge', async () => {
    stubApi('demo')
    render(<App />)

    const button = await screen.findByRole('button', { name: 'Edit layout' })
    expect((button as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('TODO: needs server-side layouts')).toBeDefined()
  })
})

describe('Sparkline', () => {
  it('draws one point per value and nothing for fewer than two', () => {
    const { container, rerender } = render(<Sparkline values={[1, 3, 2]} label="x" />)
    expect(container.querySelector('polyline')?.getAttribute('points')?.split(' ')).toHaveLength(3)
    rerender(<Sparkline values={[1]} label="x" />)
    expect(container.querySelector('svg')).toBeNull()
  })
})
