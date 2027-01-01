import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, getJson } from './client'

const HEALTH = { status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 }

/** A fetch stub that resolves to a JSON response without using the network. */
function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 404 ? 'Not Found' : '',
    json: async () => body,
  } as unknown as Response
}

/** A fetch stub whose body is not JSON, like a proxy error page. */
function nonJsonResponse(status: number): Response {
  return {
    ok: false,
    status,
    statusText: 'Internal Server Error',
    json: async () => {
      throw new SyntaxError('Unexpected token < in JSON')
    },
  } as unknown as Response
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('getJson', () => {
  it('returns the parsed JSON body on 200', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(HEALTH))
    vi.stubGlobal('fetch', fetchMock)

    const signal = new AbortController().signal
    await expect(getJson('/api/health', signal)).resolves.toEqual(HEALTH)
    expect(fetchMock).toHaveBeenCalledWith('/api/health', {
      signal,
      headers: { Accept: 'application/json' },
    })
  })

  it('throws ApiError with the status and detail on 404', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'unknown service' }, 404)))

    const error: unknown = await getJson('/api/services/missing').catch((reason: unknown) => reason)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 404, message: 'unknown service' })
  })

  it('throws ApiError with the status for a non-JSON error body', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => nonJsonResponse(502)))

    const error: unknown = await getJson('/api/services').catch((reason: unknown) => reason)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 502 })
  })

  it('carries the seconds of a Retry-After header on 429', async () => {
    const limited = (headers: Record<string, string>) =>
      new Response(JSON.stringify({ detail: 'too many tries' }), { status: 429, headers })
    vi.stubGlobal('fetch', vi.fn(async () => limited({ 'Retry-After': '90' })))
    await expect(getJson('/api/services')).rejects.toMatchObject({ status: 429, retryAfter: 90 })

    vi.stubGlobal('fetch', vi.fn(async () => limited({})))
    await expect(getJson('/api/services')).rejects.toMatchObject({ status: 429, retryAfter: null })
  })

  it.each([
    [
      [
        { loc: ['body', 'password'], msg: 'String should have at least 12 characters', type: 'x' },
        { loc: ['body', 'role'], msg: "Input should be 'admin' or 'viewer'", type: 'y' },
      ],
      "password: String should have at least 12 characters; role: Input should be 'admin' or 'viewer'",
    ],
    [[{ loc: ['body'], msg: 'Field required', type: 'x' }], 'Field required'],
    [[null, { msg: 3 }], 'Request failed (422)'],
    [[], 'Request failed (422)'],
  ])('makes a readable line of a 422', async (detail, message) => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail }, 422)))
    await expect(getJson('/api/services')).rejects.toMatchObject({ status: 422, message })
  })
})
