import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import topology from '../test/fixtures/topology.json'
import { withSession } from '../test/session'
import { canRun, copyLine } from './checks'

function jsonResponse(body: unknown): Response {
  return { ok: true, status: 200, statusText: '', json: async () => body } as unknown as Response
}

interface Posted {
  path: string
  body: Record<string, unknown>
}

function stubApi(mode: 'demo' | 'live', refuse = false): Posted[] {
  const answers: Record<string, unknown> = {
    '/api/health': { status: 'ok', version: '0.1.0', mode, contract: 1 },
    '/api/services': services,
    '/api/topology': topology,
  }
  const posted: Posted[] = []
  vi.stubGlobal(
    'fetch',
    withSession(async (input: unknown, init?: RequestInit) => {
      const path = String(input)
      if (init?.method === 'POST') {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>
        posted.push({ path, body })
        if (refuse) {
          return {
            ok: false,
            status: 422,
            statusText: '',
            json: async () => ({ detail: 'the port is not listed for this service' }),
          } as unknown as Response
        }
        if (path === '/api/cases') {
          return jsonResponse({ ...body, id: 7 })
        }
        return jsonResponse({
          port: null,
          ...body,
          outcome: 'pass',
          detail: 'all good',
          duration_ms: 4,
        })
      }
      if (path in answers) {
        return jsonResponse(answers[path])
      }
      throw new TypeError(`unexpected fetch: ${path}`)
    }),
  )
  return posted
}

beforeEach(() => {
  window.history.replaceState(null, '', '#/console')
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Console page', () => {
  it('has the three columns', async () => {
    stubApi('demo')
    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Manual checks' })).toBeDefined()
    expect(screen.getByRole('heading', { name: 'Timeline' })).toBeDefined()
    expect(screen.getByRole('heading', { name: 'Chat' })).toBeDefined()
  })

  it('runs a check on the chosen service and adds a timeline card', async () => {
    const user = userEvent.setup()
    const posted = stubApi('live')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    await user.selectOptions(screen.getByLabelText('Target'), 'media')
    await user.click(screen.getByRole('button', { name: 'Port' }))

    const card = (await screen.findByText('all good')).closest('li')
    expect(card?.textContent).toContain('Port · Media server:8096')
    expect(posted).toEqual([
      { path: '/api/checks', body: { kind: 'port', service: 'media', port: 8096 } },
    ])
    expect(screen.queryByText('sample data')).toBeNull()
  })

  it('puts the newest card first and re-runs the same check', async () => {
    const user = userEvent.setup()
    const posted = stubApi('demo')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'DNS lookup' }))
    await user.click(screen.getByRole('button', { name: 'HTTP' }))

    const cards = screen
      .getAllByRole('listitem')
      .filter((item) => item.classList.contains('console-card'))
    expect(cards).toHaveLength(2)
    expect(cards[0].textContent).toContain('HTTP')

    await user.click(screen.getAllByRole('button', { name: 'Re-run' })[1])
    expect(posted[2].body).toEqual({ kind: 'dns', service: 'dns' })
  })

  it('offers only checks the inventory can serve', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    const disabled = (name: string) =>
      (screen.getByRole('button', { name }) as HTMLButtonElement).disabled
    expect(disabled('Ping')).toBe(true)
    expect(disabled('Traceroute')).toBe(true)
    expect(disabled('Port')).toBe(false)
    expect(screen.getByText('TODO: needs raw sockets or a subprocess')).toBeDefined()

    await user.selectOptions(screen.getByLabelText('Target'), 'firewall')
    expect(disabled('Port')).toBe(true)
    expect(disabled('DNS lookup')).toBe(false)
  })

  it('shows why a check was refused', async () => {
    const user = userEvent.setup()
    stubApi('live', true)
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'Port' }))

    expect((await screen.findByRole('alert')).textContent).toContain('not listed')
    expect(screen.getByText('No checks yet.')).toBeDefined()
  })

  it('saves the checks of the chosen service as a case', async () => {
    const user = userEvent.setup()
    const posted = stubApi('live')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    const save = screen.getByRole('button', { name: 'Save as case' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)
    await user.click(screen.getByRole('button', { name: 'DNS lookup' }))
    await screen.findByText('all good')
    await user.click(save)

    expect(await screen.findByText(/Saved as case 7/)).toBeDefined()
    const sent = posted.find((item) => item.path === '/api/cases')?.body
    expect(sent).toMatchObject({ title: 'Console checks: DNS', service: 'dns' })
    expect((sent?.checks as string[])[0]).toContain('DNS lookup DNS: pass (4 ms) all good')
    expect(save.disabled).toBe(true)

    // Another service has its own checks to save, and its own message.
    await user.selectOptions(screen.getByLabelText('Target'), 'media')
    expect(screen.queryByText(/Saved as case/)).toBeNull()
    await user.click(screen.getByRole('button', { name: 'DNS lookup' }))
    await vi.waitFor(() => expect(save.disabled).toBe(false))
  })

  it('expands details, copies a plain-text line and clears the timeline', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await screen.findByRole('option', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'DNS lookup' }))
    await screen.findByText('all good')

    const details = screen.getByRole('button', { name: 'Details' })
    expect(details.getAttribute('aria-expanded')).toBe('false')
    await user.click(details)
    expect(details.getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByText('Started')).toBeDefined()

    await user.click(screen.getByRole('button', { name: 'Copy' }))
    const copied = await navigator.clipboard.readText()
    expect(copied).toContain('DNS lookup DNS: pass (4 ms) all good')

    await user.click(screen.getByRole('button', { name: 'Clear' }))
    expect(screen.getByText('No checks yet.')).toBeDefined()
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
      withSession(async (input: unknown) => {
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

describe('Copy', () => {
  async function copyWith(clipboard: unknown) {
    const user = userEvent.setup()
    stubApi('live')
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: clipboard })
    render(<App />)
    await screen.findByRole('option', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'DNS lookup' }))
    await screen.findByText('all good')
    await user.click(screen.getByRole('button', { name: 'Copy' }))
  }

  it('says that the line was copied', async () => {
    const writeText = vi.fn(async () => undefined)
    await copyWith({ writeText })
    expect((await screen.findByText('Copied')).getAttribute('role')).toBe('status')
    expect(writeText).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['the browser refuses', { writeText: () => Promise.reject(new Error('no')) }],
    ['there is no clipboard', undefined],
  ])('says that it could not when %s', async (_why, clipboard) => {
    await copyWith(clipboard)
    expect((await screen.findByText('Could not copy')).getAttribute('role')).toBe('status')
  })
})

describe('checks helpers', () => {
  it.each([
    ['plain http', 'http://docs.lab:3000', [3000], false],
    ['plain http on a port that often has TLS', 'http://docs.lab', [443], false],
    ['https', 'HTTPS://pve.lab:8006', [], true],
    ['no address, a TLS port', null, [80, 8443], true],
    ['no address, an unusual port', null, [80, 9443], true],
    ['no address, only the port of plain http', null, [80], false],
    ['nothing', null, [], false],
  ])('offers the TLS check for %s: %s %s', (_what, url, ports, offered) => {
    expect(canRun('tls', { url, ports })).toBe(offered)
  })

  it('formats the copy line', () => {
    const base = {
      id: 1,
      kind: 'dns' as const,
      service: 'dns',
      port: undefined,
      target: 'DNS',
      startedAt: '2026-12-06T00:00:00.000Z',
    }
    expect(copyLine({ ...base, result: null })).toContain('running')
    expect(
      copyLine({
        ...base,
        result: {
          kind: 'dns',
          service: 'dns',
          port: null,
          outcome: 'pass',
          detail: 'ok',
          durationMs: 5,
        },
      }),
    ).toBe('2026-12-06T00:00:00.000Z DNS lookup DNS: pass (5 ms) ok')
  })
})
