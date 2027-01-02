import { Fragment, useEffect, useState, type FormEvent, type ReactNode } from 'react'

import { failure, FormMessage, type Message } from './FormMessage'
import { useSession } from './useSession'
import './auth.css'

/** The frame of everything shown before the app: the name and one centred card. */
function Gate({ children }: { children: ReactNode }) {
  return (
    <div className="gate">
      <h1 className="gate-title">AuraFarm</h1>
      {children}
    </div>
  )
}

/** Shown until the hub has said who is signed in, so the login page never flashes. */
export function CheckingSession() {
  return (
    <Gate>
      <p className="gate-checking" role="status">
        Checking sign-in...
      </p>
    </Gate>
  )
}

/** The hub runs without its database: no way in, and nothing to show. The provider keeps asking. */
export function LoginUnavailable() {
  return (
    <Gate>
      <main className="gate-card">
        <h2>Login is unavailable</h2>
        <p className="gate-note" role="status">
          The hub is running, but it cannot open its user database. This page checks again by
          itself.
        </p>
      </main>
    </Gate>
  )
}

const FIRST_ADMIN = 'python -m aurafarm_hub user add <name> --role admin'

/** How to make the first admin: nobody can sign in before that. */
function FirstAdmin() {
  return (
    <section className="gate-setup" aria-labelledby="gate-setup-title">
      <h3 id="gate-setup-title">No admin yet</h3>
      <p>
        Make the first one on the hub&apos;s machine, with the hub&apos;s <code>PYTHONPATH</code>{' '}
        and <code>AURAFARM_*</code> variables:
      </p>
      <pre tabIndex={0} aria-label="Command that makes the first admin">
        <code>
          {/* A line may break between the words only, never inside "--role". */}
          {FIRST_ADMIN.split(' ').map((word, index) => (
            <Fragment key={index}>
              {index > 0 && ' '}
              <span>{word}</span>
            </Fragment>
          ))}
        </code>
      </pre>
      <p>
        With <code>start-aurafarm.ps1</code>, start it again instead: it asks for the first admin.
      </p>
      <p>Then sign in here.</p>
    </section>
  )
}

/** Name and password. On success the provider shows the app at the hash that was asked for. */
export function LoginPage({ setupNeeded, ended }: { setupNeeded: boolean; ended: boolean }) {
  const { signIn, setFormInUse } = useSession()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<Message | null>(null)

  const inUse = username !== '' || password !== ''
  useEffect(() => {
    setFormInUse(inUse)
    return () => setFormInUse(false)
  }, [inUse, setFormInUse])

  const showEnded = ended && message === null && !busy

  function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) {
      return
    }
    setBusy(true)
    setMessage(null)
    signIn(username.trim(), password).catch((error: unknown) => {
      setPassword('')
      setBusy(false)
      setMessage(failure('Could not sign in', error))
    })
  }

  return (
    <Gate>
      <main className="gate-card">
        <h2>Sign in</h2>
        {showEnded && (
          <p id="login-ended" className="gate-note" role="status">
            You were signed out
          </p>
        )}
        {setupNeeded && <FirstAdmin />}
        <FormMessage message={message} />
        <form className="auth-form" method="post" onSubmit={submit}>
          <label htmlFor="login-name">Name</label>
          <input
            id="login-name"
            name="username"
            type="text"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            aria-describedby={showEnded ? 'login-ended' : undefined}
            autoFocus
            required
            maxLength={256}
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
          <label htmlFor="login-password">Password</label>
          <input
            id="login-password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            maxLength={256}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <button type="submit" className="auth-primary" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
      </main>
      <a className="gate-link" href="#/status">
        Status page
      </a>
    </Gate>
  )
}
