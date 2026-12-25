import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import { MAX_ROWS } from '../logs/LogsPage'
import { SAMPLE_LOGS } from '../sample/logs'
import type { LogLine } from '../data/types'
import services from '../test/fixtures/services.json'
import { overallState, REFRESH_MS } from '../status/StatusPage'
import { ROLES, TIERS } from '../users/roles'

function jsonResponse(body: unknown): Response {
  return { ok: true, status: 200, statusText: '', json: async () => body } as unknown as Response
}

function stubApi(mode: 'demo' | 'live', extra: Record<string, unknown> = {}): ReturnType<typeof vi.fn> {
  const answers: Record<string, unknown> = {
    '/api/health': { status: 'ok', version: '0.1.0', mode, contract: 1 },
    '/api/services': services,
    ...extra,
  }
  const stub = vi.fn(async (input: unknown) => {
    const path = String(input)
    if (path in answers) {
      return jsonResponse(answers[path])
    }
    throw new TypeError(`unexpected fetch: ${path}`)
  })
  vi.stubGlobal('fetch', stub)
  return stub
}

function go(hash: string) {
  window.history.replaceState(null, '', hash)
}

beforeEach(() => go('#/'))
afterEach(() => vi.unstubAllGlobals())

describe('Logs page', () => {
  it('shows sample lines newest first with the TODO and sample pill in demo mode', async () => {
    stubApi('demo')
    go('#/logs')
    render(<App />)

    const table = await screen.findByRole('table')
    const rows = within(table).getAllByRole('row')
    expect(rows.length).toBeGreaterThan(50)
    expect(rows.length).toBeLessThanOrEqual(MAX_ROWS + 1)
    const times = rows.slice(1).map((row) => within(row).getAllByRole('cell')[0].textContent ?? '')
    expect(times).toEqual([...times].sort().reverse())
    expect(screen.getByText('TODO: needs /api/logs (roadmap Phase 3)')).toBeDefined()
    expect(await screen.findByText('sample data')).toBeDefined()
  })

  it('shows at most MAX_ROWS rows and says how many there are', async () => {
    const lines = SAMPLE_LOGS as LogLine[]
    const original = lines.length
    for (let index = 0; index < MAX_ROWS; index += 1) {
      lines.push({ ...lines[0], id: `extra-${index}` })
    }
    try {
      stubApi('demo')
      go('#/logs')
      render(<App />)

      const table = await screen.findByRole('table')
      expect(within(table).getAllByRole('row')).toHaveLength(MAX_ROWS + 1)
      const total = original + MAX_ROWS
      expect(screen.getByText(`Showing ${MAX_ROWS} of ${total} lines, newest first.`)).toBeDefined()
    } finally {
      lines.length = original
    }
  })

  it('filters by service, severity and text', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    go('#/logs')
    render(<App />)

    const table = await screen.findByRole('table')
    const count = () => within(table).getAllByRole('row').length - 1
    const all = count()

    await user.selectOptions(screen.getByLabelText('Severity'), 'error')
    const errors = count()
    expect(errors).toBeGreaterThan(0)
    expect(errors).toBeLessThan(all)
    for (const cell of within(table).getAllByRole('cell').filter((c) => c.hasAttribute('data-severity'))) {
      expect(cell.textContent).toBe('error')
    }

    await user.selectOptions(screen.getByLabelText('Service'), 'media')
    expect(count()).toBeLessThanOrEqual(errors)

    await user.selectOptions(screen.getByLabelText('Severity'), '')
    await user.selectOptions(screen.getByLabelText('Service'), '')
    await user.type(screen.getByLabelText('Text'), 'TRANSCODE')
    expect(count()).toBeGreaterThan(0)
    expect(within(table).getAllByText(/Transcode failed/).length).toBe(count())

    await user.clear(screen.getByLabelText('Text'))
    await user.type(screen.getByLabelText('Text'), 'zzz-nothing')
    expect(screen.getByText('No lines match.')).toBeDefined()
  })

  it('shows an empty state and no sample data in live mode', async () => {
    stubApi('live')
    go('#/logs')
    render(<App />)

    expect(await screen.findByText('No log data yet.')).toBeDefined()
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.getByText('TODO: needs /api/logs (roadmap Phase 3)')).toBeDefined()
    expect(screen.queryByText('sample data')).toBeNull()
  })
})

describe('Cases page', () => {
  it('lists sample cases and shows the detail of the selected one', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    go('#/cases')
    render(<App />)

    await user.click(await screen.findByRole('button', { name: /Docs unreachable after reboot/ }))
    const detail = screen.getByRole('region', { name: 'Case detail' })
    expect(within(detail).getByText('http docs: fail (HTTP 502)')).toBeDefined()
    expect(within(detail).getByText('resolved')).toBeDefined()
    expect(await screen.findByText('sample data')).toBeDefined()
  })

  it('has a disabled New case button with its TODO', async () => {
    stubApi('demo')
    go('#/cases')
    render(<App />)

    expect((screen.getByRole('button', { name: 'New case' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('TODO: needs cases store')).toBeDefined()
  })

  it('is empty in live mode', async () => {
    stubApi('live')
    go('#/cases')
    render(<App />)

    expect(await screen.findByText('No cases yet.')).toBeDefined()
    expect(screen.queryByText(/Docs unreachable/)).toBeNull()
    expect(screen.queryByText('sample data')).toBeNull()
  })
})

describe('Users page', () => {
  it('renders the role matrix from the roadmap in both modes', async () => {
    for (const mode of ['demo', 'live'] as const) {
      stubApi(mode)
      go('#/users')
      const { unmount } = render(<App />)
      const matrix = await screen.findByRole('table', { name: /What each role may do/ })
      for (const tier of TIERS) {
        expect(within(matrix).getByRole('columnheader', { name: tier })).toBeDefined()
      }
      for (const role of ROLES) {
        expect(within(matrix).getByRole('rowheader', { name: new RegExp(`^${role.name}`) })).toBeDefined()
      }
      unmount()
      vi.unstubAllGlobals()
    }
  })

  it('has the roadmap roles', () => {
    expect(ROLES.map((role) => role.name)).toEqual([
      'Owner',
      'Operator',
      'Developer',
      'Household',
      'Guest / Kiosk',
      'AI agent',
    ])
    expect(ROLES.every((role) => role.grants.length === TIERS.length)).toBe(true)
  })

  it('shows sample users with every edit control disabled in demo mode', async () => {
    stubApi('demo')
    go('#/users')
    render(<App />)

    expect(await screen.findByText('Alex (sample)')).toBeDefined()
    expect((screen.getByRole('button', { name: 'Add user' }) as HTMLButtonElement).disabled).toBe(true)
    const selects = screen.getAllByRole('combobox')
    expect(selects.length).toBeGreaterThan(0)
    for (const select of selects) {
      expect((select as HTMLSelectElement).disabled).toBe(true)
    }
    expect(screen.getByText('TODO: needs auth and RBAC')).toBeDefined()
  })

  it('has no users in live mode', async () => {
    stubApi('live')
    go('#/users')
    render(<App />)

    expect(await screen.findByText('No users yet.')).toBeDefined()
    expect(screen.queryByText('Alex (sample)')).toBeNull()
  })
})

describe('Settings page', () => {
  it('shows the hub version, mode and contract', async () => {
    stubApi('demo', { '/api/instances': [] })
    go('#/settings')
    render(<App />)

    const hub = await screen.findByText('0.1.0')
    const list = hub.closest('dl')
    expect(list?.textContent).toContain('demo')
    expect(list?.textContent).toContain('1')
    expect(await screen.findByText('No adapter instances are configured.')).toBeDefined()
  })

  it('says when the adapter instances cannot be loaded', async () => {
    stubApi('demo')
    go('#/settings')
    render(<App />)

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Could not load adapter instances')
    expect(screen.queryByRole('table', { name: 'Adapter instances' })).toBeNull()
    expect(screen.queryByText('No adapter instances are configured.')).toBeNull()
  })

  it('lists the adapter instances with their health', async () => {
    stubApi('live', {
      '/api/instances': [
        {
          key: 'proxmox:sample',
          adapter: 'proxmox',
          adapter_name: 'Proxmox VE',
          instance: 'sample',
          version: '0.1.0',
          category: ['hypervisor'],
          capabilities: ['health', 'metrics'],
          health: { status: 'down', reason: 'timeout', checked_at: '2026-12-25T10:00:00Z' },
        },
      ],
    })
    go('#/settings')
    render(<App />)

    const table = await screen.findByRole('table', { name: 'Adapter instances' })
    const row = within(table).getAllByRole('row')[1]
    expect(row.textContent).toContain('proxmox:sample')
    expect(row.textContent).toContain('Proxmox VE')
    expect(row.textContent).toContain('down timeout')
    expect(screen.queryByText('sample data')).toBeNull()
  })

  it('has the Not built yet table', async () => {
    stubApi('live')
    go('#/settings')
    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Not built yet' })).toBeDefined()
    expect(screen.getByRole('columnheader', { name: 'Needs' })).toBeDefined()
  })
})

describe('Status page', () => {
  it('is the guest view without the sidebar and without hostnames', async () => {
    stubApi('demo')
    go('#/status')
    const { container } = render(<App />)

    expect(await screen.findByText('Name lookups')).toBeDefined()
    expect(screen.queryByRole('navigation', { name: 'Main' })).toBeNull()
    expect(screen.queryByText(/Hub 0\.1\.0/)).toBeNull()
    expect(screen.queryByText('DEMO')).toBeNull()
    const text = container.textContent ?? ''
    for (const host of ['pve1', 'pve2', 'opnsense', 'truenas', 'homeassistant']) {
      expect(text).not.toContain(host)
    }
    expect(text).not.toMatch(/\d+\.\d+\.\d+\.\d+/)
    expect(container.querySelector('a')).toBeNull()
    expect(screen.getByText('TODO: needs public tiles setting')).toBeDefined()
  })

  it('takes tile state from the real service health', async () => {
    stubApi('demo')
    go('#/status')
    render(<App />)

    const dns = (await screen.findByText('Name lookups')).closest('li')
    expect(dns?.textContent).toContain('Up')
    const home = screen.getByText('Home automation').closest('li')
    expect(home?.textContent).toContain('Down')
    const firewall = screen.getByText('Internet').closest('li')
    expect(firewall?.textContent).toContain('Unknown')
    expect(screen.getByRole('status').textContent).toBe('Some services are down')
  })

  it('shows an empty state in live mode', async () => {
    stubApi('live')
    go('#/status')
    render(<App />)

    expect(await screen.findByText('No services are shown on this page yet.')).toBeDefined()
    expect(screen.queryByText('Name lookups')).toBeNull()
  })

  it('says the status is unavailable when the hub is down', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('offline')
      }),
    )
    go('#/status')
    render(<App />)

    expect(await screen.findByText('Status is unavailable right now')).toBeDefined()
    expect(screen.queryByText('No services are shown on this page yet.')).toBeNull()
  })

  it('says the status is unavailable when service health cannot be read', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: unknown) => {
        if (String(input) === '/api/health') {
          return jsonResponse({ status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 })
        }
        throw new TypeError('offline')
      }),
    )
    go('#/status')
    render(<App />)

    expect(await screen.findByText('Status is unavailable right now')).toBeDefined()
    expect(screen.queryByText('Name lookups')).toBeNull()
  })

  it('marks sample tiles as sample data', async () => {
    stubApi('demo')
    go('#/status')
    render(<App />)

    expect(await screen.findByText('sample data')).toBeDefined()
    expect(screen.queryByText('DEMO')).toBeNull()
  })

  it('does not fetch the inventory when there is no tile to show', async () => {
    const stub = stubApi('live')
    go('#/status')
    render(<App />)

    await screen.findByText('No services are shown on this page yet.')
    expect(stub.mock.calls.map((call) => String(call[0]))).toEqual(['/api/health'])
  })

  it('asks for fresh health again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const stub = stubApi('demo')
      go('#/status')
      render(<App />)
      await screen.findByText('Name lookups')
      const count = () => stub.mock.calls.filter((call) => call[0] === '/api/services').length
      expect(count()).toBe(1)
      await act(() => vi.advanceTimersByTimeAsync(REFRESH_MS))
      expect(count()).toBe(2)
    } finally {
      vi.useRealTimers()
    }
  })

  it('works out the overall state', () => {
    expect(overallState([]).key).toBe('unknown')
    expect(overallState(['up', 'up']).key).toBe('up')
    expect(overallState(['up', 'degraded']).key).toBe('degraded')
    expect(overallState(['up', 'degraded', 'down']).key).toBe('down')
    expect(overallState(['up', 'unknown']).key).toBe('unknown')
  })
})
