import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ServiceHistory as ServiceHistoryData } from '../api/types'
import historyFixtureText from '../test/fixtures/service-history.json?raw'
import {
  HISTORY_LOADING_TEXT,
  HISTORY_NOT_RECORDING_TEXT,
  NO_EVENTS_TEXT,
  NO_SOURCE_TEXT,
  ServiceHistory,
} from './ServiceHistory'

const HISTORY = JSON.parse(historyFixtureText) as ServiceHistoryData

/** A fetch stub that resolves to a JSON response without using the network. */
function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

/** Stub `fetch` with the fixture and return the mock. */
function stubHistory(history: ServiceHistoryData = HISTORY): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(async () => jsonResponse(history))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('ServiceHistory', () => {
  it('shows the three events newest first with their badges, reasons and times', async () => {
    stubHistory()

    const { container } = render(<ServiceHistory serviceId="media" />)

    expect(screen.getByRole('heading', { name: 'Recent health' })).toBeDefined()
    const items = await screen.findAllByRole('listitem')

    expect(items).toHaveLength(3)
    expect(within(items[0]).getByText('up').getAttribute('data-health')).toBe('up')
    expect(within(items[1]).getByText('degraded').getAttribute('data-health')).toBe('degraded')
    expect(within(items[2]).getByText('down').getAttribute('data-health')).toBe('down')

    expect(within(items[1]).getByText('Disk latency above target')).toBeDefined()
    expect(within(items[1]).getByText('average wait 250 ms')).toBeDefined()
    expect(within(items[2]).getByText('Connection refused')).toBeDefined()

    const times = [...container.querySelectorAll('time')]
    expect(times.map((time) => time.getAttribute('datetime'))).toEqual([
      '2026-12-06T12:00:00+00:00',
      '2026-12-06T10:00:00+00:00',
      '2026-12-06T08:00:00+00:00',
    ])
    expect(times[0].textContent).not.toBe('')
  })

  it('renders a detail containing HTML as plain text', async () => {
    stubHistory({
      ...HISTORY,
      events: [
        {
          ...HISTORY.events[2],
          detail: '<b>bold</b> not markup',
        },
      ],
    })

    const { container } = render(<ServiceHistory serviceId="media" />)

    expect(await screen.findByText('<b>bold</b> not markup')).toBeDefined()
    expect(container.querySelector('b')).toBeNull()
  })

  it('requests the history with the encoded id and limit=20', async () => {
    const fetchMock = stubHistory()

    render(<ServiceHistory serviceId="media/share" />)

    await screen.findAllByRole('listitem')

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/services/media%2Fshare/history?limit=20',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('shows the loading text until the history arrives', () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(() => {})))

    render(<ServiceHistory serviceId="media" />)

    expect(screen.getByText(HISTORY_LOADING_TEXT)).toBeDefined()
    expect(screen.queryByRole('list')).toBeNull()
  })

  it('shows the error with Retry and loads again on a second request', async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(jsonResponse(HISTORY))
    vi.stubGlobal('fetch', fetchMock)

    render(<ServiceHistory serviceId="media" />)

    expect(await screen.findByText('History unavailable: the hub cannot be reached; check that it is running')).toBeDefined()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Retry' }))

    expect(await screen.findByText('Disk latency above target')).toBeDefined()
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('does not say so for the 503 of a proxy', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('', { status: 503 })))
    render(<ServiceHistory serviceId="media" />)
    expect(await screen.findByText(/^History unavailable: the hub is not running/)).toBeDefined()
    expect(screen.queryByText(HISTORY_NOT_RECORDING_TEXT)).toBeNull()
  })

  it('explains the reason code of an event', async () => {
    const event = { status: 'down', reason: 'auth_failed', detail: null, checked_at: '2026-12-25T10:00:00Z' }
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ ...HISTORY, events: [event] })))
    render(<ServiceHistory serviceId="media" />)
    expect((await screen.findByText(/^auth_failed/)).textContent).toContain('token or password')
  })

  it('says history is not being recorded when the hub has no store', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: 'store not open' }, 503)),
    )

    render(<ServiceHistory serviceId="media" />)

    expect(await screen.findByText(HISTORY_NOT_RECORDING_TEXT)).toBeDefined()
    expect(screen.queryByText(/^History unavailable:/)).toBeNull()
  })

  it('says there is no health source when the service has no instance', async () => {
    stubHistory({ ...HISTORY, instance: null, events: [] })

    render(<ServiceHistory serviceId="media" />)

    expect(await screen.findByText(NO_SOURCE_TEXT)).toBeDefined()
    expect(screen.queryByText(NO_EVENTS_TEXT)).toBeNull()
    expect(screen.queryByRole('list')).toBeNull()
  })

  it('says no health changes are recorded yet when the history is empty', async () => {
    stubHistory({ ...HISTORY, events: [] })

    render(<ServiceHistory serviceId="media" />)

    expect(await screen.findByText(NO_EVENTS_TEXT)).toBeDefined()
    expect(screen.queryByRole('list')).toBeNull()
  })
})
