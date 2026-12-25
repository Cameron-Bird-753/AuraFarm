// Minimal JSON client for the hub API. Only `fetch` is used: no data-fetching
// library, and callers own cancellation (pass an AbortSignal).

/** A non-2xx hub response, carrying the HTTP status and a plain-text message. */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function fallbackMessage(response: Response): string {
  return response.statusText !== '' ? response.statusText : `Request failed (${response.status})`
}

/** Read the plain-text message of an error response: `detail` when it is JSON. */
async function errorMessage(response: Response): Promise<string> {
  let body: unknown
  try {
    body = await response.json()
  } catch {
    return fallbackMessage(response)
  }
  if (body !== null && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string' && detail !== '') {
      return detail
    }
  }
  return fallbackMessage(response)
}

/** GET `path` and parse the body as JSON; non-2xx responses throw `ApiError`. */
export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    signal,
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response))
  }
  return (await response.json()) as T
}

/** Send `body` as JSON and parse the answer; non-2xx responses throw `ApiError`. */
export async function sendJson<T>(
  method: 'POST' | 'PATCH',
  path: string,
  body: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(path, {
    method,
    signal,
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response))
  }
  return (await response.json()) as T
}
