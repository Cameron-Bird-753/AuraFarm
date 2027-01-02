import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ServiceDetail, ServiceHistory, ServiceSummary } from '../api/types'
import servicesFixtureText from '../test/fixtures/services.json?raw'
import { ServicesPage } from './ServicesPage'
import { NOT_IN_INVENTORY_TEXT } from './ServiceDetailPanel'

const SERVICES = JSON.parse(servicesFixtureText) as ServiceSummary[]

/** The detail panel's history request; no events, so it adds no list items. */
const EMPTY_HISTORY: ServiceHistory = {
  service: 'dns',
  instance: 'demo:pve1:vm/101',
  events: [],
}

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 404 ? 'Not Found' : '',
    json: async () => body,
  } as unknown as Response
}

beforeEach(() => {
  window.history.replaceState(null, '', '/')
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('ServicesPage', () => {
  it('shows the loading text first and then the cards', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(SERVICES))
    vi.stubGlobal('fetch', fetchMock)

    render(<ServicesPage />)

    expect(screen.getByText('Loading services…')).toBeDefined()
    expect(await screen.findByText('DNS')).toBeDefined()
    expect(screen.getByText('Media server')).toBeDefined()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/services',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
  })

  it('shows the summary line for the fixture', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(SERVICES)))

    render(<ServicesPage />)

    expect(await screen.findByText('4 up · 1 degraded · 1 down · 1 unknown')).toBeDefined()
  })

  it('omits zero counts from the summary line', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse([SERVICES[0]])))

    render(<ServicesPage />)

    expect(await screen.findByText('1 up')).toBeDefined()
    expect(screen.queryByText(/degraded/)).toBeNull()
    expect(screen.queryByText(/down/)).toBeNull()
    expect(screen.queryByText(/unknown/)).toBeNull()
  })

  it('shows the error and Retry loads again', async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(jsonResponse(SERVICES))
    vi.stubGlobal('fetch', fetchMock)

    render(<ServicesPage />)

    expect(await screen.findByText('Could not load services: the hub cannot be reached; check that it is running')).toBeDefined()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Retry: services' }))

    expect(await screen.findByText('DNS')).toBeDefined()
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('shows the empty inventory text', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse([])))

    render(<ServicesPage />)

    expect(await screen.findByText('No services in the inventory')).toBeDefined()
  })

  it('groups by host by default, sorting groups and services by name', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(SERVICES)))

    render(<ServicesPage />)

    expect(await screen.findByText('DNS')).toBeDefined()
    expect((screen.getByLabelText('Group by') as HTMLSelectElement).value).toBe('host')
    expect(screen.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent)).toEqual(
      ['homeassistant', 'opnsense', 'pve1', 'pve2', 'truenas'],
    )
    expect(screen.getAllByRole('heading', { level: 4 }).map((heading) => heading.textContent)).toEqual(
      ['Home automation', 'Firewall', 'DNS', 'Docs', 'Media server', 'Media share', 'Storage'],
    )
  })

  it('regroups by category when the select changes', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(SERVICES)))
    const user = userEvent.setup()

    render(<ServicesPage />)

    expect(await screen.findByText('DNS')).toBeDefined()
    await user.selectOptions(screen.getByLabelText('Group by'), 'category')

    expect((screen.getByLabelText('Group by') as HTMLSelectElement).value).toBe('category')
    expect(screen.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent)).toEqual(
      ['automation', 'docs', 'media', 'network', 'storage'],
    )
    expect(screen.getAllByRole('heading', { level: 4 }).map((heading) => heading.textContent)).toEqual(
      ['Home automation', 'Docs', 'Media server', 'DNS', 'Firewall', 'Media share', 'Storage'],
    )
  })

  it('aborts the request on unmount', () => {
    let signal: AbortSignal | undefined
    const fetchMock = vi.fn((_path: string, init?: RequestInit) => {
      signal = init?.signal ?? undefined
      return new Promise<Response>(() => {})
    })
    vi.stubGlobal('fetch', fetchMock)

    const { unmount } = render(<ServicesPage />)

    expect(signal?.aborted).toBe(false)
    unmount()
    expect(signal?.aborted).toBe(true)
  })

  it('opens the panel from a card name and fetches that service detail', async () => {
    const user = userEvent.setup()
    const fetchMock = vi.fn(async (path: string) => {
      if (path === '/api/services') {
        return jsonResponse(SERVICES)
      }
      if (path === '/api/services/dns') {
        return jsonResponse({ ...SERVICES[0], dependencies: [] } satisfies ServiceDetail)
      }
      if (path.endsWith('/history?limit=20')) {
        return jsonResponse(EMPTY_HISTORY)
      }
      throw new TypeError(`unexpected fetch: ${path}`)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<ServicesPage />)

    await user.click(await screen.findByRole('button', { name: 'DNS' }))

    expect(await screen.findByText('No dependencies recorded')).toBeDefined()
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/services/dns',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
  })

  it('closes the panel with Escape and returns focus to the card name', async () => {
    const user = userEvent.setup()
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/services') {
          return jsonResponse(SERVICES)
        }
        if (path.endsWith('/history?limit=20')) {
          return jsonResponse(EMPTY_HISTORY)
        }
        return jsonResponse({ ...SERVICES[0], dependencies: [] } satisfies ServiceDetail)
      }),
    )

    render(<ServicesPage />)

    const trigger = await screen.findByRole('button', { name: 'DNS' })
    await user.click(trigger)
    expect(await screen.findByText('No dependencies recorded')).toBeDefined()

    await user.keyboard('{Escape}')

    expect(screen.queryByText('No dependencies recorded')).toBeNull()
    expect(document.activeElement).toBe(trigger)
  })

  it('closes the panel with Close and returns focus to the card name', async () => {
    const user = userEvent.setup()
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/services') {
          return jsonResponse(SERVICES)
        }
        if (path.endsWith('/history?limit=20')) {
          return jsonResponse(EMPTY_HISTORY)
        }
        return jsonResponse({ ...SERVICES[0], dependencies: [] } satisfies ServiceDetail)
      }),
    )

    render(<ServicesPage />)

    const trigger = await screen.findByRole('button', { name: 'DNS' })
    await user.click(trigger)
    expect(await screen.findByText('No dependencies recorded')).toBeDefined()

    await user.click(screen.getByRole('button', { name: 'Close' }))

    expect(screen.queryByText('No dependencies recorded')).toBeNull()
    expect(document.activeElement).toBe(trigger)
  })

  it('puts the encoded service id in the URL hash when the panel opens', async () => {
    const user = userEvent.setup()
    const shared: ServiceSummary = { ...SERVICES[0], id: 'media/share', name: 'Media share' }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/services') {
          return jsonResponse([shared])
        }
        if (path.endsWith('/history?limit=20')) {
          return jsonResponse({ ...EMPTY_HISTORY, service: 'media/share' })
        }
        return jsonResponse({ ...shared, dependencies: [] } satisfies ServiceDetail)
      }),
    )

    render(<ServicesPage />)

    await user.click(await screen.findByRole('button', { name: 'Media share' }))

    expect(window.location.hash).toBe('#/service/media%2Fshare')
    expect(await screen.findByText('No dependencies recorded')).toBeDefined()
  })

  it('sets the URL hash to #/services when the panel closes', async () => {
    const user = userEvent.setup()
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/services') {
          return jsonResponse(SERVICES)
        }
        if (path.endsWith('/history?limit=20')) {
          return jsonResponse(EMPTY_HISTORY)
        }
        return jsonResponse({ ...SERVICES[0], dependencies: [] } satisfies ServiceDetail)
      }),
    )

    render(<ServicesPage />)

    await user.click(await screen.findByRole('button', { name: 'DNS' }))
    expect(await screen.findByText('No dependencies recorded')).toBeDefined()
    expect(window.location.hash).toBe('#/service/dns')

    await user.keyboard('{Escape}')

    expect(window.location.hash).toBe('#/services')
  })

  it('opens the panel when the page loads with a service hash', async () => {
    window.history.replaceState(null, '', '#/service/dns')
    const fetchMock = vi.fn(async (path: string) => {
      if (path === '/api/services') {
        return jsonResponse(SERVICES)
      }
      if (path.endsWith('/history?limit=20')) {
        return jsonResponse(EMPTY_HISTORY)
      }
      return jsonResponse({ ...SERVICES[0], dependencies: [] } satisfies ServiceDetail)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<ServicesPage />)

    expect(await screen.findByText('No dependencies recorded')).toBeDefined()
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/services/dns',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
  })

  it('shows the 404 state for an unknown id in the hash', async () => {
    window.history.replaceState(null, '', '#/service/missing')
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/services') {
          return jsonResponse(SERVICES)
        }
        return jsonResponse({ detail: 'unknown service' }, 404)
      }),
    )

    render(<ServicesPage />)

    expect(await screen.findByText(NOT_IN_INVENTORY_TEXT)).toBeDefined()
  })

  it('follows hashchange while mounted', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/services') {
          return jsonResponse(SERVICES)
        }
        if (path.endsWith('/history?limit=20')) {
          return jsonResponse(EMPTY_HISTORY)
        }
        return jsonResponse({ ...SERVICES[0], dependencies: [] } satisfies ServiceDetail)
      }),
    )

    render(<ServicesPage />)
    expect(await screen.findByText('DNS')).toBeDefined()

    act(() => {
      window.history.replaceState(null, '', '#/service/dns')
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
    expect(await screen.findByText('No dependencies recorded')).toBeDefined()

    act(() => {
      window.history.replaceState(null, '', '/')
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
    expect(screen.queryByText('No dependencies recorded')).toBeNull()
  })

  it('removes the hashchange listener on unmount', async () => {
    const removeSpy = vi.spyOn(window, 'removeEventListener')
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(SERVICES)))

    const { unmount } = render(<ServicesPage />)
    expect(await screen.findByText('DNS')).toBeDefined()

    unmount()

    expect(removeSpy).toHaveBeenCalledWith('hashchange', expect.any(Function))
  })
})
