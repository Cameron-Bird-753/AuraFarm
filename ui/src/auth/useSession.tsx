import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'

import {
  ApiError,
  getJson,
  markAutomatic,
  onAdminRefused,
  onSessionEnded,
  send,
  sendJson,
  sessionChanged,
} from '../api/client'
import type { AuthSession, SessionUser } from '../api/types'

/** What the UI knows about the sign-in. Kept in memory only: the cookie is the hub's. */
export type SessionState =
  | { state: 'checking' }
  /** The hub did not answer: the app shows its "Hub unreachable" state, without a user. */
  | { state: 'down' }
  /** The hub answers, but without its database it cannot say who is signed in. */
  | { state: 'unavailable' }
  | {
      state: 'signed-out'
      setupNeeded: boolean
      /** The hub ended the session; the user did not sign out. */
      ended: boolean
    }
  | { state: 'signed-in'; auth: 'on' | 'off'; user: SessionUser }

interface SessionValue {
  session: SessionState
  /** How often the hub came back or the user changed: what was read before that is out of date. */
  recoveries: number
  /** Sign in; rejects with the hub's error and leaves the state alone. */
  signIn: (username: string, password: string) => Promise<void>
  /** Sign out; rejects when the hub could not end the session. */
  signOut: () => Promise<void>
  /** The login form tells whether it holds text, so that it is not taken away. */
  setFormInUse: (inUse: boolean) => void
  /** The top bar tells that the hub answered: now and then the user is checked as well. */
  onHubUp: () => void
}

const SessionContext = createContext<SessionValue>({
  session: { state: 'down' },
  recoveries: 0,
  signIn: () => Promise.reject(new Error('no session provider')),
  signOut: () => Promise.reject(new Error('no session provider')),
  setFormInUse: () => undefined,
  onHubUp: () => undefined,
})

function fromHub(body: AuthSession): SessionState {
  return body.user === null
    ? { state: 'signed-out', setupNeeded: body.setup_needed, ended: false }
    : { state: 'signed-in', auth: body.auth, user: body.user }
}

/** The hub's own 503. One from a proxy in front of it means that the hub is down. */
function isUnavailable(error: unknown): boolean {
  return error instanceof ApiError && error.status === 503 && error.message === 'login is unavailable'
}

/** How long to wait before asking again, when the hub could not say who is signed in. */
export const RETRY_MS = 5_000

/** How long to wait for an answer: a hub that hangs must not hold up the page for ever. */
const LIMIT_MS = 10_000

/** The least time between two checks of the user in an open tab, without a focus. */
export const VERIFY_MS = 60_000

/**
 * Reads `/api/auth/session` once, or until the hub answers, and ends the session
 * when any call answers 401. All tabs share the hub's cookie, so a tab that is used
 * again asks whether its user is still the one signed in, and an open one every minute.
 */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<SessionState>({ state: 'checking' })
  const [recoveries, setRecoveries] = useState(0)
  // The state of this moment, for callbacks that run between two renders.
  const latest = useRef<SessionState>(session)
  const formInUse = useRef(false)
  const signingIn = useRef(false)
  const hubAnswered = useRef<() => void>(() => undefined)

  const change = useCallback((next: SessionState) => {
    latest.current = next
    setSession(next)
  }, [])

  useEffect(() => {
    let running: AbortController | null = null
    let timer: number | undefined
    let giveUp: number | undefined

    /** Take over what a reading found; the same as before changes nothing. */
    function settle(next: SessionState) {
      const { state } = latest.current
      if (state === next.state) {
        return
      }
      if (state === 'down') {
        setRecoveries((count) => count + 1)
      }
      change(next)
    }

    function read(byItself: boolean) {
      if (running !== null) {
        return
      }
      window.clearTimeout(timer)
      const controller = new AbortController()
      running = controller
      if (byItself) {
        markAutomatic(controller.signal)
      }
      const noAnswer = (next: SessionState) => {
        running = null
        window.clearTimeout(giveUp)
        settle(next)
        timer = window.setTimeout(read, RETRY_MS, true)
      }
      giveUp = window.setTimeout(() => {
        controller.abort()
        noAnswer({ state: 'down' })
      }, LIMIT_MS)
      getJson<AuthSession>('/api/auth/session', controller.signal)
        .then((body) => {
          if (controller.signal.aborted) {
            return
          }
          running = null
          window.clearTimeout(giveUp)
          settle(fromHub(body))
        })
        .catch((error: unknown) => {
          if (!controller.signal.aborted) {
            noAnswer({ state: isUnavailable(error) ? 'unavailable' : 'down' })
          }
        })
    }

    function readAgain() {
      if (latest.current.state === 'down' || latest.current.state === 'unavailable') {
        read(true)
      }
    }

    let verifying: AbortController | null = null
    let limit: number | undefined

    /** Nobody is taken away from a login form that is in use. */
    function mayFollow(state: SessionState): boolean {
      return state.state === 'signed-in'
        ? state.auth === 'on'
        : state.state === 'signed-out' && !formInUse.current && !signingIn.current
    }

    /**
     * Follow a sign-in or sign-out in another tab. A new check replaces one that
     * still runs; no answer in time changes nothing.
     */
    function verify(byItself: boolean) {
      const before = latest.current
      if (!mayFollow(before)) {
        return
      }
      verifying?.abort()
      window.clearTimeout(limit)
      const controller = new AbortController()
      verifying = controller
      if (byItself) {
        markAutomatic(controller.signal)
      }
      limit = window.setTimeout(() => controller.abort(), LIMIT_MS)
      getJson<AuthSession>('/api/auth/session', controller.signal)
        .then((body) => {
          if (controller.signal.aborted || latest.current !== before || !mayFollow(before)) {
            return
          }
          const known = before.state === 'signed-in' ? before.user : null
          if (body.user?.username === known?.username && body.user?.role === known?.role) {
            return
          }
          sessionChanged()
          if (known !== null) {
            // The page holds what the user before could see.
            setRecoveries((count) => count + 1)
          }
          const next = fromHub(body)
          change(next.state === 'signed-out' ? { ...next, ended: true } : next)
        })
        .catch(() => undefined)
        .finally(() => {
          if (verifying === controller) {
            window.clearTimeout(limit)
          }
        })
    }

    function onFocus() {
      readAgain()
      verify(false)
    }

    let checkedAt = Date.now()
    hubAnswered.current = () => {
      // The size of the gap only: a clock that was set back must not stop this.
      if (latest.current.state === 'signed-in' && Math.abs(Date.now() - checkedAt) >= VERIFY_MS) {
        checkedAt = Date.now()
        verify(true)
      }
    }

    const stopAdminRefused = onAdminRefused(() => verify(true))
    const unsubscribe = onSessionEnded(() => {
      if (latest.current.state === 'signed-in') {
        sessionChanged()
        change({ state: 'signed-out', setupNeeded: false, ended: true })
      } else {
        // The hub is back. Ask it who is signed in: maybe nobody ever was.
        readAgain()
      }
    })
    window.addEventListener('focus', onFocus)
    read(false)
    return () => {
      hubAnswered.current = () => undefined
      running?.abort()
      verifying?.abort()
      window.clearTimeout(timer)
      window.clearTimeout(giveUp)
      window.clearTimeout(limit)
      window.removeEventListener('focus', onFocus)
      unsubscribe()
      stopAdminRefused()
    }
  }, [change])

  const signIn = useCallback(async (username: string, password: string) => {
    signingIn.current = true
    try {
      const body = await sendJson<{ user: SessionUser }>('POST', '/api/auth/login', {
        username,
        password,
      })
      sessionChanged()
      change({ state: 'signed-in', auth: 'on', user: body.user })
    } finally {
      signingIn.current = false
    }
  }, [change])

  const signOut = useCallback(async () => {
    await send('POST', '/api/auth/logout', {})
    sessionChanged()
    change({ state: 'signed-out', setupNeeded: false, ended: false })
  }, [change])

  const setFormInUse = useCallback((inUse: boolean) => {
    formInUse.current = inUse
  }, [])

  const onHubUp = useCallback(() => hubAnswered.current(), [])

  const value = useMemo(
    () => ({ session, recoveries, signIn, signOut, setFormInUse, onHubUp }),
    [session, recoveries, signIn, signOut, setFormInUse, onHubUp],
  )
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
}

/** The shared session, with the two calls that change it. */
export function useSession(): SessionValue {
  return useContext(SessionContext)
}
