import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import topology from '../test/fixtures/topology.json'
import { copyLine, parsePort } from './checks'

function jsonResponse(body: unknown): Response {
  return { ok: true, status: 200, statusText: '', json: async () => body } as unknown as Response
}

function stubApi(mode: 'demo' | 'live'): void {
  const answers: Record<string, unknown> = {
    '/api/health': { status: 'ok', version: '0.1.0', mode, contract: 1 },
    '/api/services': services,
    '/api/topology': topology,
  }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: unknown) => {
      const path = String(input)
      if (path in answers) {
        return jsonResponse(answers[path])
      }
      throw new TypeError(`unexpected fetch: ${path}`)
    }),
  )
}

beforeEach(() => {
  window.history.replaceState(null, '', '#/console')
})

afterEach(() => {
  vi.unstubAllGlobals()
})

const WAIT = { timeout: 3000 }

describe('Console page', () => {
  it('has the three columns', async () => {
    stubApi('demo')
    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Manual checks' })).toBeDefined()
    expect(screen.getByRole('heading', { name: 'Timeline' })).toBeDefined()
    expect(screen.getByRole('heading', { name: 'Chat' })).toBeDefined()
  })

  it('lists services and hosts as targets', async () => {
    stubApi('demo')
    render(<App />)

    const select = await screen.findByRole('combobox', { name: 'Target' })
    await within(select).findByRole('option', { name: 'DNS' })
    expect(within(select).getByRole('option', { name: 'pve1' })).toBeDefined()
  })

  it('runs a check, adds a timeline card, and shows the sample pill', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'Ping' }))
    expect(screen.getByText('running')).toBeDefined()

    const card = (await screen.findByText(/^(pass|warn|fail)$/, undefined, WAIT)).closest('li')
    expect(card?.textContent).toContain('Ping')
    expect(screen.getByText('sample data')).toBeDefined()
  })

  it('puts the newest card first and re-runs a check', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'Ping' }))
    await vi.waitFor(() => expect(screen.queryByText('running')).toBeNull(), WAIT)
    await user.click(screen.getByRole('button', { name: 'HTTP' }))

    const cards = screen.getAllByRole('listitem').filter((item) => item.classList.contains('console-card'))
    expect(cards).toHaveLength(2)
    expect(cards[0].textContent).toContain('HTTP')

    await vi.waitFor(() => expect(screen.queryByText('running')).toBeNull(), WAIT)
    await user.click(screen.getAllByRole('button', { name: 'Re-run' })[1])
    expect(screen.getAllByText('running')).toHaveLength(1)
    await vi.waitFor(() => expect(screen.queryByText('running')).toBeNull(), WAIT)
    expect(screen.getAllByText(/^(pass|warn|fail)$/)).toHaveLength(3)
  })

  it('checks the port number before a Port check', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    const input = screen.getByLabelText('Port number (for the Port check)')
    for (const bad of ['', '0', '65536', 'abc', '80x']) {
      await user.clear(input)
      if (bad !== '') {
        await user.type(input, bad)
      }
      await user.click(screen.getByRole('button', { name: 'Port' }))
      expect(screen.getByRole('alert').textContent).toContain('1 to 65535')
      expect(screen.getByText('No checks yet.')).toBeDefined()
    }
    await user.clear(input)
    await user.type(input, '8096')
    await user.click(screen.getByRole('button', { name: 'Port' }))
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.getByText(/:8096/)).toBeDefined()
    await vi.waitFor(() => expect(screen.queryByText('running')).toBeNull(), WAIT)
  })

  it('expands details, copies a plain-text line and clears the timeline', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'DNS lookup' }))
    await vi.waitFor(() => expect(screen.queryByText('running')).toBeNull(), WAIT)

    const details = screen.getByRole('button', { name: 'Details' })
    expect(details.getAttribute('aria-expanded')).toBe('false')
    await user.click(details)
    expect(details.getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByText('Started')).toBeDefined()

    await user.click(screen.getByRole('button', { name: 'Copy' }))
    const copied = await navigator.clipboard.readText()
    expect(copied).toMatch(/DNS lookup DNS: (pass|warn|fail) \(\d+ ms\)/)

    await user.click(screen.getByRole('button', { name: 'Clear' }))
    expect(screen.getByText('No checks yet.')).toBeDefined()
  })

  it('disables the checks in live mode and shows the TODO', async () => {
    stubApi('live')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    for (const name of ['Ping', 'DNS lookup', 'Port', 'HTTP', 'TLS', 'Traceroute']) {
      expect((screen.getByRole('button', { name }) as HTMLButtonElement).disabled).toBe(true)
    }
    expect(screen.getByText('TODO: needs /api/checks')).toBeDefined()
    expect(screen.queryByText('sample data')).toBeNull()
  })

  it('shows the chat panel inert, with an example in demo mode only', async () => {
    stubApi('demo')
    const { unmount } = render(<App />)

    expect(await screen.findByText('Example conversation')).toBeDefined()
    expect(screen.getByText("Why can't I reach Docs?")).toBeDefined()
    expect((screen.getByLabelText('Message') as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('TODO: needs LLM provider and hub MCP')).toBeDefined()
    unmount()

    stubApi('live')
    render(<App />)
    expect(await screen.findByText('No conversation yet.')).toBeDefined()
    expect(screen.queryByText("Why can't I reach Docs?")).toBeNull()
  })

  it('renders target names as plain text', async () => {
    const hostile = [{ ...services[0], id: 'x', name: '<img src=x onerror=alert(1)>' }]
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: unknown) => {
        const path = String(input)
        if (path === '/api/health') return jsonResponse({ status: 'ok', version: '0', mode: 'demo', contract: 1 })
        if (path === '/api/services') return jsonResponse(hostile)
        if (path === '/api/topology') return jsonResponse({ nodes: [], edges: [] })
        throw new TypeError(path)
      }),
    )
    const { container } = render(<App />)
    await screen.findByRole('option', { name: '<img src=x onerror=alert(1)>' })
    expect(container.querySelector('img')).toBeNull()
  })
})

describe('checks helpers', () => {
  it('parses ports', () => {
    expect(parsePort('1')).toBe(1)
    expect(parsePort(' 65535 ')).toBe(65535)
    for (const bad of ['', '0', '65536', '-1', '1.5', '1e3', '123456']) {
      expect(parsePort(bad)).toBeNull()
    }
  })

  it('formats the copy line', () => {
    const base = { id: 1, kind: 'ping' as const, target: 'DNS', startedAt: '2026-12-06T00:00:00.000Z' }
    expect(copyLine({ ...base, result: null })).toContain('running')
    expect(
      copyLine({
        ...base,
        result: { kind: 'ping', target: 'DNS', outcome: 'pass', detail: 'ok', durationMs: 5 },
      }),
    ).toBe('2026-12-06T00:00:00.000Z Ping DNS: pass (5 ms) ok')
  })
})
