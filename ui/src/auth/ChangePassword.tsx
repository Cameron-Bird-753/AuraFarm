import { useState, type FormEvent } from 'react'

import { send } from '../api/client'
import { failure, FormMessage, type Message } from './FormMessage'
import { NewPasswordFields, NO_PASSWORD, passwordProblem } from './NewPassword'
import { UsernameHint } from './UsernameHint'
import { useSession } from './useSession'
import './auth.css'

/** Settings: change your own password. Not there when the hub runs without login. */
export function ChangePassword() {
  const { session } = useSession()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState(NO_PASSWORD)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<Message | null>(null)

  if (session.state !== 'signed-in' || session.auth === 'off') {
    return null
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) {
      return
    }
    const problem = passwordProblem(next)
    if (problem !== null) {
      setMessage({ kind: 'error', text: problem })
      return
    }
    setBusy(true)
    setMessage(null)
    send('POST', '/api/auth/password', { current, new: next.value })
      .then(() => setMessage({ kind: 'done', text: 'Password changed' }))
      .catch((error: unknown) => setMessage(failure('Password not changed', error)))
      .finally(() => {
        setCurrent('')
        setNext(NO_PASSWORD)
        setBusy(false)
      })
  }

  return (
    <section className="auth-panel" aria-labelledby="change-password-title">
      <h3 id="change-password-title">Change password</h3>
      <FormMessage message={message} />
      <form className="auth-form" method="post" onSubmit={submit}>
        <UsernameHint username={session.user.username} />
        <label htmlFor="change-password-current">Current password</label>
        <input
          id="change-password-current"
          type="password"
          autoComplete="current-password"
          required
          maxLength={256}
          value={current}
          onChange={(event) => setCurrent(event.target.value)}
        />
        <NewPasswordFields id="change-password" password={next} onChange={setNext} />
        <button type="submit" className="auth-primary" disabled={busy}>
          Change password
        </button>
      </form>
    </section>
  )
}
