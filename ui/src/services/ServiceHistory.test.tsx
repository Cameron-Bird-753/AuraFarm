import { render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ServiceHistory as ServiceHistoryData } from '../api/types'
import historyFixtureText from '../test/fixtures/service-history.json?raw'
import { ServiceHistory } from './ServiceHistory'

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
})
