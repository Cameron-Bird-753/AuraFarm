import { useState } from 'react'

import { failure, FormMessage, type Message } from './FormMessage'
import { useSession } from './useSession'
import './auth.css'

/** In the top bar: who is signed in and Sign out, or a pill when the hub runs without login. */
export function UserBar() {
  const { session, signOut } = useSession()
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<Message | null>(null)

  if (session.state !== 'signed-in') {
    return null
  }
  if (session.auth === 'off') {
    return (
      <span className="pill" data-kind="login-off">
        login off
      </span>
    )
  }

  function leave() {
    setBusy(true)
    setMessage(null)
    signOut().catch((error: unknown) => {
      setBusy(false)
      setMessage(failure('Could not sign out', error))
    })
  }

  return (
    <div className="user-bar">
      <FormMessage message={message} />
      <span className="user-bar-name">{session.user.username}</span>
      <span className="user-bar-role">{session.user.role}</span>
      <button type="button" disabled={busy} onClick={leave}>
        Sign out
      </button>
    </div>
  )
}
