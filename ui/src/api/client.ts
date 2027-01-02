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
let adminRefused: (() => void) | null = null
let hubAnswer: ((answered: boolean) => void) | null = null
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
 * Call `listener` when the hub says "admin only". The UI offers a viewer nothing
 * that needs an admin, so somebody else may have signed in from another tab.
 */
export function onAdminRefused(listener: () => void): () => void {
  adminRefused = listener
  return () => {
    if (adminRefused === listener) {
      adminRefused = null
    }
  }
}

/**
 * Call `listener` after every request, with whether the hub answered it. Requests that
 * were given up say nothing. Returns the unsubscribe.
 */
export function onHubAnswer(listener: (answered: boolean) => void): () => void {
  hubAnswer = listener
  return () => {
    if (hubAnswer === listener) {
      hubAnswer = null
    }
  }
}

/** The top bar's own question, which needs no report. */
const HEALTH_PATH = '/api/health'

function report(path: string, answered: boolean): void {
  if (path !== HEALTH_PATH) {
    hubAnswer?.(answered)
  }
}

/**
 * Call at every sign-in and sign-out: a late 401 to a request from before it
 * says nothing about the session of now, so it is not reported.
 */
export function sessionChanged(): void {
  sessionNumber += 1
}

export const UNREACHABLE = 'the hub cannot be reached; check that it is running'
const NOT_THE_HUB = 'the answer did not come from the hub; check the address or the proxy'

const ADMIN_ONLY = 'only an admin can do this'

/** The hub's own 503 when it runs without its database; a proxy's 503 has another text. */
export const STORE_CLOSED = "the hub cannot open its database; the hub's log says why"

/** Answers of the hub that are too short to act on, in plain words. */
const PLAIN: ReadonlyMap<string, string> = new Map([
  ['admin only', ADMIN_ONLY],
  ['store not open', STORE_CLOSED],
])

/** For an answer without a reason. A proxy sends a 500 or 502-504 when the hub is not running. */
function fallbackMessage(response: Response): string {
  if (response.status >= 500) {
    return `the hub is not running or had an error (${response.status}); try again, then look at the hub's log`
  }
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

/** The hub's own message of an error response, `detail` in JSON; null when there is none. */
async function hubMessage(response: Response): Promise<string | null> {
  let body: unknown
  try {
    body = await response.json()
  } catch {
    return null
  }
  if (body !== null && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string' && detail !== '') {
      return PLAIN.get(detail) ?? detail
    }
    return invalidFields(detail)
  }
  return null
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
  let response: Response
  try {
    response = await fetch(path, init)
  } catch (error) {
    if (init.signal?.aborted === true) {
      throw error
    }
    report(path, false)
    throw new Error(UNREACHABLE, { cause: error })
  }
  if (response.ok) {
    return response
  }
  if (response.status === 401 && path !== LOGIN_PATH && startedIn === sessionNumber) {
    sessionEnded?.()
  }
  const own = await hubMessage(response)
  // Without the hub's own words an error may come from a proxy in front of it.
  if (own !== null || response.status >= 500) {
    report(path, own !== null)
  }
  const message = own ?? fallbackMessage(response)
  if (response.status === 403 && message === ADMIN_ONLY && startedIn === sessionNumber) {
    adminRefused?.()
  }
  throw new ApiError(response.status, message, retryAfter(response))
}

async function readJson<T>(path: string, response: Response, signal?: AbortSignal): Promise<T> {
  try {
    const body = (await response.json()) as T
    report(path, true)
    return body
  } catch (error) {
    if (signal?.aborted === true) {
      throw error
    }
    throw new Error(error instanceof SyntaxError ? NOT_THE_HUB : UNREACHABLE, { cause: error })
  }
}

/** Requests that no user asked for. */
const automatic = new WeakSet<AbortSignal>()

/**
 * Say that the request with this signal is made by the page itself. The hub then does
 * not count it as use of the session, so an open tab still reaches the idle limit.
 */
export function markAutomatic(signal: AbortSignal): void {
  automatic.add(signal)
}

/** GET `path` and parse the body as JSON; non-2xx responses throw `ApiError`. */
export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (signal !== undefined && automatic.has(signal)) {
    headers['X-AuraFarm-Automatic'] = '1'
  }
  const response = await request(path, { signal, headers })
  return readJson<T>(path, response, signal)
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
  return readJson<T>(path, await send(method, path, body, signal), signal)
}
