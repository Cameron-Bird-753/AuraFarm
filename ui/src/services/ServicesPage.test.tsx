import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ServiceSummary } from '../api/types'
import servicesFixtureText from '../test/fixtures/services.json?raw'
import { ServicesPage } from './ServicesPage'

const SERVICES = JSON.parse(servicesFixtureText) as ServiceSummary[]

function jsonResponse(body: unknown): Response {
  return {
    ok: true,
    status: 200,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

afterEach(() => {
  vi.unstubAllGlobals()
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

    expect(await screen.findByText('Could not load services: Failed to fetch')).toBeDefined()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Retry' }))

    expect(await screen.findByText('DNS')).toBeDefined()
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('shows the empty inventory text', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse([])))

    render(<ServicesPage />)

    expect(await screen.findByText('No services in the inventory')).toBeDefined()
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
})
