import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PAGE_MS, TOP_BAR_MS } from '../api/refresh'
import { App } from '../app/App'
import discovery from '../test/fixtures/discovery.json'
import services from '../test/fixtures/services.json'
import { goTo, liveHub } from '../test/hub'
import { answer } from '../test/session'

/** A hub that the test can stop and start; `calls` are the paths asked, without the session. */
function stoppable(replies: Parameters<typeof liveHub>[0] = {}) {
  const inner = liveHub(replies)
  const hub = { stopped: false, calls: [] as string[] }
  vi.stubGlobal('fetch', (input: unknown, init?: RequestInit) => {
    hub.calls.push(String(input))
    return hub.stopped ? Promise.reject(new TypeError('Failed to fetch')) : inner(input, init)
  })
  return hub
}

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const click = (name: string | RegExp) => {
  const button = screen.getByRole('button', { name })
  button.focus()
  fireEvent.click(button)
  return button
}
const type = (label: string, value: string) => {
  const field = screen.getByLabelText(label) as HTMLInputElement
  field.focus()
  fireEvent.change(field, { target: { value } })
  return field
}
const DNS = services.find((item) => item.id === 'dns')
const withDns = (status: string) => [
  { ...DNS, health: { status, reason: null, detail: null, checked_at: '2027-01-01T10:00:00Z' } },
]
const CASE = {
  id: 3, title: 'Docs are gone', service: 'docs', status: 'open', symptoms: 'Page is blank', root_cause: '', resolution: '',
  opened_at: '2026-12-25T10:00:00Z', resolved_at: null, checks: [],
}

beforeEach(() => {
  window.localStorage.clear()
  vi.useFakeTimers()
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('A hub that stops while the page is open', () => {
  it('is named in the top bar with the time of the last news, and comes back by itself', async () => {
    vi.setSystemTime(new Date(2027, 0, 1, 10, 0, 0))
    const hub = stoppable()
    goTo('#/services')
    render(<App />)
    await wait(0)
    expect(screen.getByText('Hub 0.1.0 · live mode')).toBeDefined()

    hub.stopped = true
    await wait(TOP_BAR_MS)
    const news = new Date(2027, 0, 1, 10, 0, 0).toLocaleTimeString()
    expect(screen.getByText(`Hub not answering, last news ${news}`).dataset.state).toBe('down')
    expect(screen.queryByText('LIVE')).toBeNull()
    // The list stays, marked as old, with the time it is from.
    expect(screen.getByRole('button', { name: 'DNS' })).toBeDefined()
    expect(screen.getByText(/^Old data/).textContent).toContain(`read at ${news}`)

    hub.stopped = false
    await wait(5_000)
    expect(screen.getByText('Hub 0.1.0 · live mode')).toBeDefined()
    expect(screen.queryByText(/^Old data/)).toBeNull()
  })

  it('is noticed at once when a page gets no answer', async () => {
    const hub = stoppable()
    goTo('#/services')
    render(<App />)
    await wait(1_000)
    hub.stopped = true
    click('DNS')
    await wait(0)
    expect(screen.getByText(/^Hub not answering/)).toBeDefined()
  })

  it('is asked by the top bar only, less and less often', async () => {
    const hub = stoppable()
    goTo('#/')
    render(<App />)
    await wait(0)
    hub.stopped = true
    await wait(TOP_BAR_MS)
    hub.calls.length = 0
    await wait(5 * 60_000)
    expect(new Set(hub.calls)).toEqual(new Set(['/api/health']))
    // 5, 10 and 20 s, and then every 30 s.
    expect(hub.calls.length).toBeLessThanOrEqual(12)

    hub.stopped = false
    hub.calls.length = 0
    await wait(30_000)
    for (const path of ['/api/services', '/api/topology', '/api/discovery', '/api/resources']) {
      expect(hub.calls.filter((call) => call === path), path).toHaveLength(1)
    }
  })

  it('leaves a half-written case alone: text, focus and cursor', async () => {
    const hub = stoppable()
    goTo('#/cases')
    render(<App />)
    await wait(0)
    click('New case')
    await wait(0)
    const field = type('Title', 'Half a sentence')
    field.setSelectionRange(4, 6)
    hub.stopped = true
    await wait(2 * PAGE_MS)
    hub.stopped = false
    await wait(2 * PAGE_MS)
    expect(screen.queryByText(/^Old data/)).toBeNull()
    expect(screen.getByLabelText('Title')).toBe(field)
    expect(field.value).toBe('Half a sentence')
    expect(document.activeElement).toBe(field)
    expect([field.selectionStart, field.selectionEnd]).toEqual([4, 6])
  })

  it('leaves the Console timeline of the demo alone', async () => {
    const hub = stoppable({
      '/api/health': { status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 },
      '/api/checks': { kind: 'dns', service: 'dns', port: null, outcome: 'pass', detail: 'all good', duration_ms: 1 },
    })
    goTo('#/console')
    render(<App />)
    await wait(0)
    click('DNS lookup')
    await wait(0)
    hub.stopped = true
    await wait(TOP_BAR_MS)
    expect(screen.getByText(/^Hub not answering/)).toBeDefined()
    expect(screen.getByText('all good')).toBeDefined()
  })

  it('takes the keyboard to the page when a focused Retry goes away by itself', async () => {
    const hub = stoppable()
    hub.stopped = false
    goTo('#/')
    render(<App />)
    await wait(0)
    hub.stopped = true
    goTo('#/topology')
    fireEvent(window, new Event('hashchange'))
    await wait(0)
    screen.getByRole('button', { name: 'Retry: topology' }).focus()
    hub.stopped = false
    await wait(30_000)
    expect(screen.getByRole('group', { name: 'Topology map' })).toBeDefined()
    expect(document.activeElement).toBe(screen.getByRole('main'))
  })
})

describe('Pages that update themselves', () => {
  it.each([
    ['#/', '/api/services'],
    ['#/', '/api/resources'],
    ['#/services', '/api/services'],
    ['#/topology', '/api/topology'],
    ['#/discovery', '/api/discovery'],
    ['#/cases', '/api/cases?limit=200'],
    ['#/settings', '/api/instances'],
    ['#/users', '/api/users'],
    ['#/status', '/api/status'],
  ])('%s reads %s every PAGE_MS, and not in a hidden tab', async (hash, path) => {
    const hub = stoppable({ '/api/users': [], '/api/status': { services: [] } })
    goTo(hash)
    render(<App />)
    await wait(0)
    const count = () => hub.calls.filter((call) => call === path).length
    expect(count()).toBe(1)
    await wait(PAGE_MS)
    expect(count()).toBe(2)
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    hub.calls.length = 0
    await wait(10 * PAGE_MS)
    expect(hub.calls).toEqual([])
  })

  it('shows the new health and keeps the focus on the same button', async () => {
    let status = 'up'
    stoppable({ '/api/services': () => answer(withDns(status)) })
    goTo('#/')
    render(<App />)
    await wait(0)
    const pin = screen.getByRole('button', { name: 'Pin DNS' })
    pin.focus()
    status = 'down'
    await wait(PAGE_MS)
    expect(within(pin.closest('li') as HTMLElement).getByText('down')).toBeDefined()
    expect(document.activeElement).toBe(pin)
  })

  it('updates the open details without taking the focus', async () => {
    let status = 'up'
    let gone = false
    stoppable({
      '/api/services/dns': () =>
        gone ? answer({ detail: 'unknown service' }, 404) : answer({ ...withDns(status)[0], dependencies: [] }),
      '/api/services/dns/history?limit=20': { service: 'dns', instance: null, events: [] },
    })
    goTo('#/service/dns')
    render(<App />)
    await wait(0)
    const details = screen.getByRole('complementary', { name: 'Service details' })
    const grouping = screen.getByLabelText('Group by')
    grouping.focus()
    status = 'degraded'
    await wait(PAGE_MS)
    expect(within(details).getByText('degraded')).toBeDefined()
    expect(document.activeElement).toBe(grouping)
    gone = true
    await wait(PAGE_MS)
    expect(screen.getByText('This service is no longer in the inventory')).toBeDefined()
    expect(screen.queryByText('No dependencies recorded')).toBeNull()
  })

  it('marks what one failing route left on screen, while the rest goes on', async () => {
    let broken = false
    stoppable({
      '/api/resources': () =>
        broken
          ? answer({ detail: 'out of order' }, 500)
          : answer({ hosts: [], storage: [], wan: null, errors: [] }),
    })
    goTo('#/')
    render(<App />)
    await wait(0)
    broken = true
    await wait(PAGE_MS)
    expect(screen.getAllByText(/^Old data/)).toHaveLength(1)
    expect(screen.getByText(/^Old data/).textContent).toContain('out of order')
    expect(screen.getByText('Hub 0.1.0 · live mode')).toBeDefined()
  })

  it('keeps an open password step on the Users page', async () => {
    let reads = 0
    const kim = { id: 2, username: 'kim', role: 'viewer', disabled: false, created_at: '2026-12-25T10:00:00Z' }
    stoppable({ '/api/users': () => ((reads += 1), answer(reads === 1 ? [kim] : [{ ...kim, id: 1, username: 'alex' }, kim])) })
    goTo('#/users')
    render(<App />)
    await wait(0)
    click('Set password')
    const row = screen.getByRole('form', { name: 'Set password: kim' })
    const field = within(row).getByLabelText('New password') as HTMLInputElement
    fireEvent.change(field, { target: { value: 'correct horse battery' } })
    expect(document.activeElement).toBe(field)
    await wait(PAGE_MS)
    expect(screen.getByText('alex')).toBeDefined()
    expect(field.isConnected).toBe(true)
    expect(field.value).toBe('correct horse battery')
    expect(document.activeElement).toBe(field)
  })

  it('"Run again" asks the services; the page itself takes the shared answer', async () => {
    const hub = stoppable({ '/api/discovery?fresh=true': { ...discovery, matched: 77 } })
    goTo('#/discovery')
    render(<App />)
    await wait(PAGE_MS)
    expect(hub.calls).not.toContain('/api/discovery?fresh=true')
    const button = click('Run again')
    fireEvent.click(button)
    fireEvent.click(button)
    await wait(0)
    expect(screen.getByText('Matched: 77')).toBeDefined()
    expect(hub.calls.filter((call) => call === '/api/discovery?fresh=true')).toHaveLength(1)
    expect(document.activeElement).toBe(button)
  })
})

describe('A session that ends while the page updates itself', () => {
  it('shows the login page once and asks for no more page data', async () => {
    const refused: string[] = []
    let over = false
    const inner = liveHub()
    vi.stubGlobal('fetch', async (input: unknown, init?: RequestInit) => {
      const path = String(input)
      if (!over || path === '/api/health' || path === '/api/auth/session') {
        return inner(input, init)
      }
      refused.push(path)
      return answer({ detail: 'sign in' }, 401)
    })
    goTo('#/')
    render(<App />)
    await wait(0)
    over = true
    await wait(PAGE_MS)
    expect(screen.getByText('You were signed out')).toBeDefined()
    const count = refused.length
    // The dashboard's sources, each asked at most once.
    expect(refused).toEqual([...new Set(refused)])
    expect(count).toBeLessThanOrEqual(5)
    const field = type('Password', 'half a passw')
    await wait(10 * PAGE_MS)
    expect(refused).toHaveLength(count)
    expect(screen.getByLabelText('Password')).toBe(field)
    expect(field.value).toBe('half a passw')
    expect(document.activeElement).toBe(field)
  })
})

describe('A page that is left open', () => {
  it.each(['', 'services', 'topology', 'discovery', 'backups', 'changes', 'logs', 'cases', 'settings', 'users'])(
    '#/%s asks by itself only with the mark that does not extend the login',
    async (page) => {
      const inner = liveHub({
        '/api/backups': { max_age_days: 8, checked_at: '2027-01-01T00:00:00Z', guests: [], jobs: [], job_failures: [], storages: [], gaps: [], errors: [] },
        '/api/changes': { changes: [], total: 0, history: [], gaps: [], errors: [] },
        '/api/users': [],
      })
      const unmarked: string[] = []
      let left = false
      vi.stubGlobal('fetch', (input: unknown, init?: RequestInit) => {
        const open = ['/api/health', '/api/status'].includes(String(input))
        if (left && !open && !('X-AuraFarm-Automatic' in (init?.headers ?? {}))) {
          unmarked.push(String(input))
        }
        return inner(input, init)
      })
      goTo(`#/${page}`)
      render(<App />)
      await wait(0)
      left = true
      await wait(3 * PAGE_MS)
      expect(unmarked).toEqual([])
    },
  )
})

describe('A case that somebody else changes', () => {
  function caseHub() {
    const hub = { item: { ...CASE }, sent: [] as unknown[], hold: null as null | Promise<void>, save: null as null | Promise<void> }
    stoppable({
      '/api/cases?limit=200': async () => {
        const body = [hub.item]
        await hub.hold
        return answer(body)
      },
      '/api/cases/3': async (init?: RequestInit) => {
        const changes = JSON.parse(String(init?.body)) as object
        hub.sent.push(changes)
        await hub.save
        hub.item = { ...hub.item, ...changes }
        return answer(hub.item)
      },
    })
    goTo('#/cases')
    render(<App />)
    return hub
  }

  it('shows the change in the open case', async () => {
    const hub = caseHub()
    await wait(0)
    click(/Docs are gone/)
    hub.item = { ...CASE, status: 'resolved', root_cause: 'Disk full' }
    await wait(PAGE_MS)
    expect(screen.getByText('Disk full')).toBeDefined()
    expect(screen.getByRole('button', { name: 'Reopen' })).toBeDefined()
  })

  it('says so in the form, keeps the text, and saves only what was changed here', async () => {
    const hub = caseHub()
    await wait(0)
    click(/Docs are gone/)
    click('Edit')
    await wait(0)
    const field = type('Resolution', 'Made room')
    await wait(PAGE_MS)
    expect(screen.queryByText(/changed somewhere else/)).toBeNull()
    hub.item = { ...CASE, root_cause: 'Disk full' }
    await wait(PAGE_MS)
    expect(screen.getByText(/changed somewhere else/)).toBeDefined()
    expect(field.value).toBe('Made room')
    expect(document.activeElement).toBe(field)
    click('Save')
    await wait(0)
    expect(hub.sent).toEqual([{ resolution: 'Made room' }])
    expect(screen.getByText('Disk full')).toBeDefined()
  })

  it('does not go back to a list from before the save', async () => {
    const hub = caseHub()
    await wait(0)
    click(/Docs are gone/)
    // The list is being read when the case is saved, and that older answer comes last.
    let release: () => void = () => undefined
    hub.hold = new Promise((resolve) => (release = resolve))
    await wait(PAGE_MS)
    click('Resolve')
    await wait(0)
    expect(screen.getByRole('button', { name: 'Reopen' })).toBeDefined()
    release()
    await wait(0)
    expect(screen.getByRole('button', { name: 'Reopen' })).toBeDefined()
    expect(screen.getByRole('button', { name: /Docs are gone/ }).textContent).toContain('resolved')
  })

  it('shows the saved case when an older list came during the save', async () => {
    const hub = caseHub()
    await wait(0)
    click(/Docs are gone/)
    let release: () => void = () => undefined
    hub.save = new Promise((resolve) => (release = resolve))
    click('Resolve')
    await wait(PAGE_MS)
    // The list that is read after the save is slow: what is on screen must be right without it.
    hub.hold = new Promise(() => undefined)
    hub.save = null
    release()
    await wait(0)
    expect(screen.getByRole('button', { name: 'Reopen' })).toBeDefined()
  })

  it('says when the open case is not in the list, which is what keeps it up to date', async () => {
    caseHub()
    await wait(0)
    click(/Docs are gone/)
    vi.stubGlobal('fetch', async (input: unknown) => answer(String(input).startsWith('/api/cases') ? [] : {}))
    await wait(PAGE_MS)
    expect(screen.getByText(/^Not in the list shown here/)).toBeDefined()
  })
})
