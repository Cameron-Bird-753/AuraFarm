import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ServiceDetail, ServiceHistory } from '../api/types'
import detailFixtureText from '../test/fixtures/service-detail.json?raw'
import {
  FIRST_PROBLEM_TEXT,
  NOT_IN_INVENTORY_TEXT,
  ServiceDetailPanel,
} from './ServiceDetailPanel'

const DETAIL = JSON.parse(detailFixtureText) as ServiceDetail

/** The history request the panel makes after the detail; empty by default. */
const EMPTY_HISTORY: ServiceHistory = {
  service: 'media',
  instance: 'demo:pve2:vm/105',
  events: [],
}

/** A fetch stub that resolves to a JSON response without using the network. */
function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 404 ? 'Not Found' : '',
    json: async () => body,
  } as unknown as Response
}

/** Stub `fetch` with the detail fixture and an empty history, returning the mock. */
function stubDetail(detail: ServiceDetail = DETAIL): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(async (path: string) =>
    path.endsWith('/history?limit=20') ? jsonResponse(EMPTY_HISTORY) : jsonResponse(detail),
  )
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('ServiceDetailPanel', () => {
  it('loads the detail and shows the fields, health and dependencies in API order', async () => {
    const fetchMock = stubDetail()

    render(<ServiceDetailPanel serviceId="media" onClose={vi.fn()} />)

    expect(screen.getByText('Loading service…')).toBeDefined()
    expect(await screen.findByRole('heading', { name: 'Media server' })).toBeDefined()
    expect(screen.getByText('pve2')).toBeDefined()
    expect(screen.getByText('media')).toBeDefined()
    expect(screen.getByText('demo:pve2:vm/105')).toBeDefined()
    expect(screen.getByRole('heading', { name: 'Depends on' })).toBeDefined()
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/services/media',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )

    const items = screen.getAllByRole('listitem')
    expect(items).toHaveLength(3)
    expect(within(items[0]).getByText('Storage')).toBeDefined()
    expect(within(items[1]).getByText('Media share')).toBeDefined()
    expect(within(items[2]).getByText('DNS')).toBeDefined()
    expect(within(items[1]).getByText('degraded').getAttribute('data-health')).toBe('degraded')
    expect(within(items[0]).getByText('up').getAttribute('data-health')).toBe('up')
  })

  it('marks only the first dependency that is not up', async () => {
    stubDetail()

    render(<ServiceDetailPanel serviceId="media" onClose={vi.fn()} />)

    const items = await screen.findAllByRole('listitem')
    expect(within(items[0]).queryByText(FIRST_PROBLEM_TEXT)).toBeNull()
    expect(within(items[1]).getByText(FIRST_PROBLEM_TEXT)).toBeDefined()
    expect(within(items[2]).queryByText(FIRST_PROBLEM_TEXT)).toBeNull()
  })

  it('shows no marker when every dependency is up', async () => {
    const allUp: ServiceDetail = {
      ...DETAIL,
      dependencies: DETAIL.dependencies.map((dependency) => ({
        ...dependency,
        health_status: 'up',
      })),
    }
    stubDetail(allUp)

    render(<ServiceDetailPanel serviceId="media" onClose={vi.fn()} />)

    expect(await screen.findAllByRole('listitem')).toHaveLength(3)
    expect(screen.queryByText(FIRST_PROBLEM_TEXT)).toBeNull()
  })

  it('says "No dependencies recorded" when the chain is empty', async () => {
    stubDetail({ ...DETAIL, dependencies: [] })

    render(<ServiceDetailPanel serviceId="media" onClose={vi.fn()} />)

    expect(await screen.findByText('No dependencies recorded')).toBeDefined()
    expect(screen.queryByRole('list')).toBeNull()
  })

  it('shows the 404 text when the service is gone', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'unknown service' }, 404)))

    render(<ServiceDetailPanel serviceId="missing" onClose={vi.fn()} />)

    expect(await screen.findByText(NOT_IN_INVENTORY_TEXT)).toBeDefined()
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull()
  })

  it('shows the error and Retry loads again', async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockImplementation(async (path: string) =>
        path.endsWith('/history?limit=20') ? jsonResponse(EMPTY_HISTORY) : jsonResponse(DETAIL),
      )
    vi.stubGlobal('fetch', fetchMock)

    render(<ServiceDetailPanel serviceId="media" onClose={vi.fn()} />)

    expect(await screen.findByText('Could not load service: the hub cannot be reached; check that it is running')).toBeDefined()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Retry' }))

    expect(await screen.findByRole('heading', { name: 'Media server' })).toBeDefined()
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3))
  })

  it('encodes an id containing a slash in the fetched URLs', async () => {
    const paths: string[] = []
    const shared: ServiceDetail = { ...DETAIL, id: 'media/share' }
    const fetchMock = vi.fn(async (path: string) => {
      paths.push(path)
      return path.endsWith('/history?limit=20') ? jsonResponse(EMPTY_HISTORY) : jsonResponse(shared)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<ServiceDetailPanel serviceId="media/share" onClose={vi.fn()} />)

    await screen.findByRole('heading', { name: 'Media server' })
    await waitFor(() => expect(paths).toHaveLength(2))
    expect(paths).toEqual([
      '/api/services/media%2Fshare',
      '/api/services/media%2Fshare/history?limit=20',
    ])
  })

  it('renders an API detail containing HTML as plain text', async () => {
    const withHtml: ServiceDetail = {
      ...DETAIL,
      health:
        DETAIL.health === null
          ? null
          : { ...DETAIL.health, detail: '<b>bold</b> not markup' },
    }
    stubDetail(withHtml)

    const { container } = render(<ServiceDetailPanel serviceId="media" onClose={vi.fn()} />)

    expect(await screen.findByText('<b>bold</b> not markup')).toBeDefined()
    expect(container.querySelector('b')).toBeNull()
  })

  it('aborts the history request when the panel closes', async () => {
    let historySignal: AbortSignal | undefined
    const fetchMock = vi.fn((path: string, init?: RequestInit) => {
      if (path.endsWith('/history?limit=20')) {
        historySignal = init?.signal ?? undefined
        return new Promise<Response>(() => {})
      }
      return Promise.resolve(jsonResponse(DETAIL))
    })
    vi.stubGlobal('fetch', fetchMock)

    const { unmount } = render(<ServiceDetailPanel serviceId="media" onClose={vi.fn()} />)

    await screen.findByRole('heading', { name: 'Media server' })
    await waitFor(() => expect(historySignal).toBeDefined())
    expect(historySignal?.aborted).toBe(false)

    unmount()

    expect(historySignal?.aborted).toBe(true)
  })

  it('aborts the old history request when the service changes', async () => {
    const historySignals: AbortSignal[] = []
    const fetchMock = vi.fn((path: string, init?: RequestInit) => {
      if (path.endsWith('/history?limit=20')) {
        historySignals.push(init?.signal as AbortSignal)
        return new Promise<Response>(() => {})
      }
      const id = path.slice('/api/services/'.length)
      return Promise.resolve(jsonResponse({ ...DETAIL, id }))
    })
    vi.stubGlobal('fetch', fetchMock)

    const { rerender } = render(<ServiceDetailPanel serviceId="media" onClose={vi.fn()} />)

    await screen.findByRole('heading', { name: 'Media server' })
    await waitFor(() => expect(historySignals).toHaveLength(1))
    expect(historySignals[0].aborted).toBe(false)

    rerender(<ServiceDetailPanel serviceId="dns" onClose={vi.fn()} />)

    await waitFor(() => expect(historySignals).toHaveLength(2))
    expect(historySignals[0].aborted).toBe(true)
    expect(historySignals[1].aborted).toBe(false)
  })
})
