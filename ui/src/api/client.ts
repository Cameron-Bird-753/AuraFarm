// Minimal JSON client for the hub API. Only `fetch` is used: no data-fetching
// library, and callers own cancellation (pass an AbortSignal).

/** A non-2xx hub response, carrying the HTTP status and a plain-text message. */
export class ApiError extends Error {
  readonly status: number
  /** Seconds from a `Retry-After` header; null without one. */
  readonly retryAfter: number | null

  constructor(status: number, message: string, retryAfter: number | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.retryAfter = retryAfter
  }
}

/** A 401 here means a wrong password, not an ended session. */
const LOGIN_PATH = '/api/auth/login'

let sessionEnded: (() => void) | null = null
let sessionNumber = 0

/** Call `listener` when the hub says that the session is over. Returns the unsubscribe. */
export function onSessionEnded(listener: () => void): () => void {
  sessionEnded = listener
  return () => {
    if (sessionEnded === listener) {
      sessionEnded = null
    }
  }
}

/**
 * Call at every sign-in and sign-out: a late 401 to a request from before it
 * says nothing about the session of now, so it is not reported.
 */
export function sessionChanged(): void {
  sessionNumber += 1
}

function fallbackMessage(response: Response): string {
  return response.statusText !== '' ? response.statusText : `Request failed (${response.status})`
}

/**
 * A readable line for the `detail` of a 422, a list of `{loc, msg, type}`:
 * "password: String should have at least 12 characters". Null for anything else.
 */
function invalidFields(detail: unknown): string | null {
  if (!Array.isArray(detail)) {
    return null
  }
  const lines = detail.flatMap((item: unknown) => {
    const { loc, msg } = (item ?? {}) as { loc?: unknown; msg?: unknown }
    if (typeof msg !== 'string' || msg === '') {
      return []
    }
    // The first part only says where the value was sent: the body, the path or the query.
    const field = Array.isArray(loc) ? loc.slice(1).join('.') : ''
    return [field === '' ? msg : `${field}: ${msg}`]
  })
  return lines.length === 0 ? null : lines.join('; ')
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
    return invalidFields(detail) ?? fallbackMessage(response)
  }
  return fallbackMessage(response)
}

function retryAfter(response: Response): number | null {
  if (response.status !== 429) {
    return null
  }
  const seconds = Number.parseInt(response.headers.get('Retry-After') ?? '', 10)
  return Number.isNaN(seconds) ? null : seconds
}

/** Every call goes through here: the one place that sees a 401 and throws `ApiError`. */
async function request(path: string, init: RequestInit): Promise<Response> {
  const startedIn = sessionNumber
  const response = await fetch(path, init)
  if (response.ok) {
    return response
  }
  if (response.status === 401 && path !== LOGIN_PATH && startedIn === sessionNumber) {
    sessionEnded?.()
  }
  throw new ApiError(response.status, await errorMessage(response), retryAfter(response))
}

/** GET `path` and parse the body as JSON; non-2xx responses throw `ApiError`. */
export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await request(path, { signal, headers: { Accept: 'application/json' } })
  return (await response.json()) as T
}

/** Send `body` as JSON without reading the answer's body; non-2xx responses throw `ApiError`. */
export async function send(
  method: 'POST' | 'PATCH',
  path: string,
  body: unknown,
  signal?: AbortSignal,
): Promise<Response> {
  return request(path, {
    method,
    signal,
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

/** Send `body` as JSON and parse the answer; non-2xx responses throw `ApiError`. */
export async function sendJson<T>(
  method: 'POST' | 'PATCH',
  path: string,
  body: unknown,
  signal?: AbortSignal,
): Promise<T> {
  return (await (await send(method, path, body, signal)).json()) as T
}
