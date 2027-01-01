import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react'

import type { HubUser } from '../api/types'
import { failure, FormMessage, type Message } from '../auth/FormMessage'
import { NewPasswordFields, NO_PASSWORD, passwordProblem } from '../auth/NewPassword'
import { updateUser } from '../data'

type Action = 'role' | 'disabled' | 'password'

/** One user with the three things an admin can change. Each opens a step that has to be confirmed. */
export function UserRow({
  user,
  isSelf,
  onChanged,
}: {
  user: HubUser
  isSelf: boolean
  onChanged: () => void
}) {
  const [action, setAction] = useState<Action | null>(null)
  const [password, setPassword] = useState(NO_PASSWORD)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<Message | null>(null)
  const opener = useRef<HTMLButtonElement | null>(null)

  const name = user.username
  const otherRole = user.role === 'admin' ? 'viewer' : 'admin'
  const who = isSelf ? 'You are' : 'They are'
  const step = {
    role: {
      open: `Make ${otherRole}`,
      question: `Make ${name} ${otherRole === 'admin' ? 'an admin' : 'a viewer'}? ${who} signed out everywhere.`,
      confirm: `Yes, make ${otherRole}`,
      changes: { role: otherRole } as const,
      done: `${name} is now ${otherRole}`,
    },
    disabled: user.disabled
      ? {
          open: 'Enable',
          question: `Let ${name} sign in again?`,
          confirm: 'Yes, enable',
          changes: { disabled: false },
          done: `${name} is enabled`,
        }
      : {
          open: 'Disable',
          question: `Disable ${name}? ${who} signed out everywhere and cannot sign in.`,
          confirm: 'Yes, disable',
          changes: { disabled: true },
          done: `${name} is disabled`,
        },
    password: {
      open: 'Set password',
      question: `New password for ${name}. ${who} signed out everywhere.`,
      confirm: 'Save password',
      changes: { password: password.value },
      done: `New password set for ${name}`,
    },
  }

  function open(next: Action, button: HTMLButtonElement) {
    opener.current = button
    setMessage(null)
    setPassword(NO_PASSWORD)
    setAction(next)
  }

  function cancel() {
    setPassword(NO_PASSWORD)
    setMessage(null)
    setAction(null)
    opener.current?.focus()
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (action === null || busy) {
      return
    }
    const problem = action === 'password' ? passwordProblem(password) : null
    if (problem !== null) {
      setMessage({ kind: 'error', text: problem })
      return
    }
    const { changes, done } = step[action]
    setBusy(true)
    setMessage(null)
    updateUser(user.id, changes)
      .then(() => {
        setMessage({ kind: 'done', text: done })
        setAction(null)
        onChanged()
      })
      .catch((error: unknown) => setMessage(failure('Not changed', error)))
      .finally(() => {
        setPassword(NO_PASSWORD)
        setBusy(false)
      })
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === 'Escape' && !busy) {
      cancel()
    }
  }

  const created = new Date(user.created_at)
  return (
    <li className="users-row" data-disabled={user.disabled}>
      <div className="users-who">
        <span className="users-name">{name}</span>
        <span className="users-tag" data-role={user.role}>
          {user.role}
        </span>
        {user.disabled && <span className="users-tag">disabled</span>}
        {isSelf && <span className="users-note">you</span>}
        <span className="users-note users-since">
          since {Number.isNaN(created.getTime()) ? user.created_at : created.toLocaleDateString()}
        </span>
      </div>
      <div className="users-actions" role="group" aria-label={`Change ${name}`}>
        {(['role', 'password', 'disabled'] as const).map((key) => (
          <button
            key={key}
            type="button"
            disabled={busy}
            aria-expanded={action === key}
            onClick={(event) => open(key, event.currentTarget)}
          >
            {step[key].open}
          </button>
        ))}
      </div>
      <FormMessage message={message} />
      {action !== null && (
        <form
          key={action}
          className="users-step auth-form"
          aria-label={`${step[action].open}: ${name}`}
          onSubmit={submit}
          onKeyDown={onKeyDown}
        >
          <p>{step[action].question}</p>
          {action === 'password' && (
            <NewPasswordFields
              id={`user-${user.id}`}
              password={password}
              onChange={setPassword}
              autoFocus
            />
          )}
          <div className="users-actions">
            {/* Cancel comes first and has the focus: a second Enter changes nothing. */}
            <button type="button" disabled={busy} autoFocus={action !== 'password'} onClick={cancel}>
              Cancel
            </button>
            <button type="submit" className="users-confirm" disabled={busy}>
              {step[action].confirm}
            </button>
          </div>
        </form>
      )}
    </li>
  )
}
