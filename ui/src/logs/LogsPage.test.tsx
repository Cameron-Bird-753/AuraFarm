import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import type { LogGroup, LogLine, LogStatus } from '../data/logs'
import { goTo } from '../test/hub'
import { ADMIN, answer, VIEWER, withSession } from '../test/session'
import { REFRESH_MS } from './useLogFeed'

function line(id: number, changes: Partial<LogLine> = {}): LogLine {
  return {
    id,
    received_at: new Date(Date.parse('2027-01-01T12:00:00Z') + id * 1000).toISOString(),
    claimed_at: null,
    source: 'syslog-udp',
    sender: '10.0.0.1',
    claimed_host: null,
    host: 'fw',
    service: null,
    app: 'dhcpd',
    severity: 'info',
    text: `line ${id}`,
    ...changes,
  }
}

const STATUS: LogStatus = {
  receiver: { state: 'on', listen: '10.0.0.5:5514', error: null },
  counts: { received: 5, refused: 0, dropped: 0, cut: 0, stored: 5, waiting: 0 },
  last_refused: null,
  since: '2027-01-01T10:00:00Z',
  kept: { lines: 5, max_lines: 200000, max_days: 14, oldest_at: null },
  hosts: [{ id: 'fw', name: 'Firewall box' }],
  services: [{ id: 'dns', name: 'DNS' }],
}

type Reply = (query: URLSearchParams) => Response | Promise<Response>

/** A hub with a log: `calls` holds every query for lines or groups. */
function logHub(lines: Reply, status: Partial<LogStatus> | null = {}, groups: LogGroup[] = []) {
  const calls: URLSearchParams[] = []
  const hub = { lines, status, calls }
  const stub = vi.fn(async (input: unknown, init?: RequestInit) => {
    const { pathname, searchParams } = new URL(String(input), 'http://hub')
    const ended = new Promise<never>((_, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('ended', 'AbortError')))
    })
    ended.catch(() => undefined)
    switch (pathname) {
      case '/api/health':
        return answer({ status: 'ok', version: '0.1.0', mode: 'live', contract: 1 })
      case '/api/logs':
        calls.push(searchParams)
        return Promise.race([hub.lines(searchParams), ended])
      case '/api/logs/groups':
        calls.push(searchParams)
        return answer({ groups, more: false })
      case '/api/logs/status':
        return hub.status === null ? answer({}, 500) : answer({ ...STATUS, ...hub.status })
      default:
        return answer({ detail: 'not in this test' }, 404)
    }
  })
  vi.stubGlobal('fetch', withSession(stub, ADMIN))
  return { hub, stub }
}

const page = (lines: LogLine[], next: string | null = null) => answer({ lines, next })
const last = <T,>(list: T[]) => list[list.length - 1]
const shown = () =>
  within(screen.getByRole('list', { name: 'Log lines' }))
    .getAllByRole('listitem')
    .map((item) => item.querySelector('.logs-text')?.textContent)

beforeEach(() => goTo('#/logs'))
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('Logs page', () => {
  it('shows the lines of the hub as plain text', async () => {
    logHub(() => page([line(2, { text: '<b>bold</b>', severity: 'error' }), line(1)]))
    render(<App />)

    expect(await screen.findByText('<b>bold</b>')).toBeDefined()
    expect(shown()).toEqual(['<b>bold</b>', 'line 1'])
    expect(screen.getByText('Showing 2 lines, newest first.').getAttribute('role')).toBe('status')
    expect(screen.queryByText(/TODO/)).toBeNull()
    expect(screen.queryByText('sample data')).toBeNull()
  })

  it('opens a line for what the sender claims', async () => {
    const user = userEvent.setup()
    logHub(() => page([line(1, { claimed_at: '2027-01-01T09:00:00', claimed_host: 'other', host: null })]))
    render(<App />)

    const button = await screen.findByRole('button', { name: 'Details' })
    await user.click(button)

    expect(button.getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByText('2027-01-01 09:00:00 (the sender does not say its time zone)')).toBeDefined()
    expect(screen.getByText('syslog over UDP (the sender can be forged)')).toBeDefined()
    expect(screen.getByText('other')).toBeDefined()
  })

  it('keeps the filters in the address and asks the hub with them', async () => {
    const user = userEvent.setup()
    const { hub } = logHub(() => page([line(1)]))
    render(<App />)
    await screen.findByText('line 1')

    await user.selectOptions(screen.getByLabelText('Service'), 'DNS')
    await user.selectOptions(screen.getByLabelText('Host'), 'Firewall box')
    await user.selectOptions(screen.getByLabelText('Severity'), 'warning and worse')
    await user.selectOptions(screen.getByLabelText('Time'), 'Last hour')
    await user.type(screen.getByLabelText('Text'), '100% _a&b')

    await waitFor(() => expect(last(hub.calls).get('q')).toBe('100% _a&b'))
    const query = last(hub.calls)
    expect(query.get('service')).toBe('dns')
    expect(query.get('host')).toBe('fw')
    expect(query.get('severity')).toBe('warning')
    const ago = Date.now() - Date.parse(query.get('since') ?? '')
    expect(Math.abs(ago - 3_600_000)).toBeLessThan(5000)
    const kept = new URLSearchParams(window.location.hash.slice('#/logs?'.length))
    expect(Object.fromEntries(kept)).toEqual({
      range: '1h', service: 'dns', host: 'fw', severity: 'warning', q: '100% _a&b',
    })
    // Typing asked once, not nine times.
    expect(hub.calls.filter((call) => call.has('q'))).toHaveLength(1)
  })

  it('opens with the filters of the address, and the menu link clears them', async () => {
    goTo('#/logs?severity=error&q=disk&service=gone&range=nonsense')
    const { hub } = logHub(() => page([line(1)]))
    render(<App />)
    await screen.findByText('line 1')

    expect(Object.fromEntries(hub.calls[0])).toEqual({
      severity: 'error', q: 'disk', service: 'gone', limit: '100',
    })
    expect(screen.getByLabelText<HTMLInputElement>('Text').value).toBe('disk')
    expect(screen.getByLabelText<HTMLSelectElement>('Service').value).toBe('gone')

    act(() => {
      goTo('#/logs')
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
    await waitFor(() => expect(Object.fromEntries(last(hub.calls))).toEqual({ limit: '100' }))
    expect(screen.getByLabelText<HTMLInputElement>('Text').value).toBe('')
  })

  it('says that nothing matches, and clears the filters', async () => {
    const user = userEvent.setup()
    goTo('#/logs?q=zzz')
    logHub((query) => page(query.has('q') ? [] : [line(1)]))
    render(<App />)

    expect(await screen.findByText('No lines match these filters.')).toBeDefined()
    await user.click(screen.getByRole('button', { name: 'Clear filters' }))

    expect(await screen.findByText('line 1')).toBeDefined()
    expect(window.location.hash).toBe('#/logs')
  })

  it('says that the receiver is off and how to switch it on', async () => {
    logHub(() => page([]), { receiver: { state: 'off', listen: null, error: null } })
    render(<App />)

    expect(await screen.findByText(/The syslog receiver is off/)).toBeDefined()
    expect(screen.getByText('How to switch it on')).toBeDefined()
    expect(screen.getByText('AURAFARM_SYSLOG=10.0.0.5:5514')).toBeDefined()
    expect(screen.getByText('No lines yet.')).toBeDefined()
  })

  it('says why the receiver failed, and what was dropped and refused', async () => {
    logHub(() => page([]), {
      receiver: { state: 'failed', listen: '10.0.0.5:514', error: 'another program uses this port' },
      counts: { ...STATUS.counts, dropped: 1, refused: 3 },
      last_refused: '10.0.0.77',
    })
    render(<App />)

    expect(
      await screen.findByText(/cannot listen for syslog on 10.0.0.5:514: another program uses this port/),
    ).toBeDefined()
    expect(screen.getByText(/^1 line was dropped/)).toBeDefined()
    expect(screen.getByText(/^3 lines were refused, the last from 10.0.0.77/)).toBeDefined()
  })

  it('says that it failed, and tries again', async () => {
    const user = userEvent.setup()
    const { hub } = logHub(() => answer({ detail: 'the search took too long' }, 503))
    render(<App />)

    const retry = await screen.findByRole('button', { name: 'Retry: logs' })
    expect(screen.getByText('Could not load logs: the search took too long')).toBeDefined()
    expect(screen.queryByText('No lines yet.')).toBeNull()
    hub.lines = () => page([line(1)])
    await user.click(retry)

    expect(await screen.findByText('line 1')).toBeDefined()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('does not show old lines as the answer to new filters that failed', async () => {
    const user = userEvent.setup()
    logHub((query) => (query.has('severity') ? answer({ detail: 'broken' }, 500) : page([line(1)])))
    render(<App />)
    await screen.findByText('line 1')

    await user.selectOptions(screen.getByLabelText('Severity'), 'critical')

    expect(await screen.findByText('Could not load logs: broken')).toBeDefined()
    expect(screen.queryByText('line 1')).toBeNull()
  })

  it('an answer that comes late does not replace a newer one', async () => {
    const user = userEvent.setup()
    let late: (response: Response) => void = () => undefined
    logHub((query) =>
      query.has('severity')
        ? page([line(2, { text: 'new' })])
        : new Promise<Response>((resolve) => {
            late = resolve
          }),
    )
    render(<App />)
    await user.selectOptions(await screen.findByLabelText('Severity'), 'critical')
    await screen.findByText('new')
    await act(async () => late(page([line(1, { text: 'old' })])))

    expect(shown()).toEqual(['new'])
  })

  it('loads older lines, holds the list meanwhile, and goes back to the newest', async () => {
    const user = userEvent.setup()
    const { hub } = logHub((query) =>
      query.get('before') === '5-3' ? page([line(2), line(1)]) : page([line(4), line(3)], '5-3'),
    )
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Load older' }))

    await screen.findByText('line 1')
    expect(shown()).toEqual(['line 4', 'line 3', 'line 2', 'line 1'])
    expect(screen.getByText(/Paused while you read older lines/)).toBeDefined()
    // The pressed button is gone, the keyboard is not.
    expect(document.activeElement?.textContent).toBe('No older lines.')

    hub.lines = () => page([line(9)])
    await user.click(screen.getByRole('button', { name: 'Resume' }))
    await screen.findByText('line 9')
    expect(shown()).toEqual(['line 9'])
  })

  it('does not load older lines of the old filters while new ones load', async () => {
    const user = userEvent.setup()
    let finish: (response: Response) => void = () => undefined
    logHub((query) => {
      if (query.has('before')) return page([line(1, { text: 'mixed in' })])
      if (!query.has('severity')) return page([line(4)], '5-3')
      return new Promise<Response>((resolve) => {
        finish = resolve
      })
    })
    render(<App />)
    const older = await screen.findByRole('button', { name: 'Load older' })
    await user.selectOptions(screen.getByLabelText('Severity'), 'critical')
    await screen.findByText('Searching…')
    await user.click(older)
    await act(async () => finish(page([line(9)])))

    expect(await screen.findByText('Showing 1 line, newest first.')).toBeDefined()
    expect(shown()).toEqual(['line 9'])
  })

  it('keeps the lines when older ones cannot be loaded', async () => {
    const user = userEvent.setup()
    logHub((query) =>
      query.has('before') ? answer({ detail: 'broken' }, 500) : page([line(4)], '5-3'),
    )
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Load older' }))

    expect(await screen.findByText('Could not load older lines: broken')).toBeDefined()
    expect(shown()).toEqual(['line 4'])
    expect(screen.getByRole('button', { name: 'Load older' })).toBeDefined()
  })

  it('reads again by itself until it is paused, and keeps the lines when that fails', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const { hub } = logHub(() => page([line(1)]))
    render(<App />)
    await screen.findByText('line 1')

    hub.lines = () => page([line(2), line(1)])
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_MS))
    expect(shown()).toEqual(['line 2', 'line 1'])

    hub.lines = () => answer({ detail: 'broken' }, 500)
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_MS))
    expect(screen.getByText('Could not load logs: broken')).toBeDefined()
    expect(screen.getByText('The lines below are from before that.')).toBeDefined()
    expect(shown()).toEqual(['line 2', 'line 1'])

    await user.click(screen.getByRole('button', { name: 'Pause' }))
    const calls = hub.calls.length
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_MS * 3))
    expect(hub.calls).toHaveLength(calls)
  })

  it('shows groups of similar lines', async () => {
    const user = userEvent.setup()
    const { text, severity, host, service, app, source } = line(1, { text: 'took 5 ms', source: 'demo' })
    const group = { text, severity, host, service, app, source, count: 1200 }
    const { hub } = logHub(() => page([line(1)]), {}, [
      { ...group, first_at: '2027-01-01T10:00:00Z', last_at: '2027-01-01T11:00:00Z' },
    ])
    render(<App />)
    await screen.findByText('line 1')
    await user.click(screen.getByRole('button', { name: 'Similar lines' }))

    expect(await screen.findByText('1 group of similar lines, largest first.')).toBeDefined()
    expect(screen.getByText('took 5 ms')).toBeDefined()
    expect(screen.getByText(/^first seen/)).toBeDefined()
    expect(window.location.hash).toBe('#/logs?view=groups')
    expect(last(hub.calls).has('limit')).toBe(false)
  })

  it('marks made-up lines and says so in the top bar', async () => {
    logHub(() => page([line(1, { source: 'demo' })]))
    render(<App />)

    expect(await screen.findByText('demo')).toBeDefined()
    expect(await screen.findByText('sample data')).toBeDefined()
  })

  it('asks nothing for a viewer and has no link for one', async () => {
    const { stub } = logHub(() => page([line(1)]))
    vi.stubGlobal('fetch', withSession(stub, VIEWER))
    render(<App />)

    expect(await screen.findByText('Only an admin can do this')).toBeDefined()
    expect(screen.queryByRole('link', { name: 'Logs' })).toBeNull()
    expect(stub.mock.calls.some(([input]) => String(input).startsWith('/api/logs'))).toBe(false)
  })

  it('marks what it reads by itself, so that an open tab does not keep the login alive', async () => {
    vi.useFakeTimers()
    const { stub } = logHub(() => page([line(1)]))
    render(<App />)
    await act(() => vi.advanceTimersByTimeAsync(10))
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_MS))
    const marks = (path: string) =>
      stub.mock.calls
        .filter(([input]) => String(input).split('?')[0] === path)
        .map(([, init]) => 'X-AuraFarm-Automatic' in (init?.headers ?? {}))
    expect(marks('/api/logs')).toEqual([false, true])
    expect(marks('/api/logs/status')).toEqual([false, true])
  })
})
