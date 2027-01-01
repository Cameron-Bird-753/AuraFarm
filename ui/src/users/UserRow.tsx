import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'

import type { HubUser } from '../api/types'
import { failure, FormMessage, type Message } from '../auth/FormMessage'
import { NewPasswordFields, NO_PASSWORD, passwordProblem } from '../auth/NewPassword'
import { UsernameHint } from '../auth/UsernameHint'
import { updateUser } from '../data'

type Action = 'role' | 'password' | 'disabled'
type Changes = Partial<Pick<HubUser, 'role' | 'disabled'>>

/** What one button does, in words and as the change that is sent. */
interface Step {
  action: Action
  open: string
  question: string
  confirm: string
  /** Empty for a password: that comes from the fields. */
  changes: Changes
  done: string
}

/** The three steps for a user as they are now. */
function stepsFor({ username: name, role, disabled }: HubUser, isSelf: boolean): Step[] {
  const otherRole = role === 'admin' ? 'viewer' : 'admin'
  const signedOut = `${isSelf ? 'You' : 'They'} are signed out everywhere`
  return [
    {
      action: 'role',
      open: `Make ${otherRole}`,
      question: `Make ${name} ${otherRole === 'admin' ? 'an admin' : 'a viewer'}? ${signedOut}.`,
      confirm: `Yes, make ${otherRole}`,
      changes: { role: otherRole },
      done: `${name} is now ${otherRole}`,
    },
    {
      action: 'password',
      open: 'Set password',
      question: `New password for ${name}. ${isSelf ? 'You stay signed in here and are signed out everywhere else' : signedOut}.`,
      confirm: 'Save password',
      changes: {},
      done: `New password set for ${name}`,
    },
    disabled
      ? {
          action: 'disabled',
          open: 'Enable',
          question: `Let ${name} sign in again?`,
          confirm: 'Yes, enable',
          changes: { disabled: false },
          done: `${name} is enabled`,
        }
      : {
          action: 'disabled',
          open: 'Disable',
          question: `Disable ${name}? ${signedOut} and cannot sign in.`,
          confirm: 'Yes, disable',
          changes: { disabled: true },
          done: `${name} is disabled`,
        },
  ]
}

/** One user with the three things an admin can change. Each opens a step that has to be confirmed. */
export function UserRow({
  user: listed,
  isSelf,
  onChanged,
}: {
  user: HubUser
  isSelf: boolean
  onChanged: () => void
}) {
  // The open step as it was when it opened: what is confirmed is what was asked,
  // also when the list has changed meanwhile.
  const [step, setStep] = useState<Step | null>(null)
  // A change the hub has accepted, on top of the list entry it was made on,
  // until the list is read again.
  const [accepted, setAccepted] = useState<{ on: HubUser; changes: Changes } | null>(null)
  const [password, setPassword] = useState(NO_PASSWORD)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<Message | null>(null)
  const opener = useRef<HTMLButtonElement | null>(null)

  const latest = useRef(listed)
  useEffect(() => {
    latest.current = listed
  }, [listed])

  const user = accepted?.on === listed ? { ...listed, ...accepted.changes } : listed
  const name = user.username

  function open(next: Step, button: HTMLButtonElement) {
    opener.current = button
    setMessage(null)
    setPassword(NO_PASSWORD)
    setStep(next)
  }

  function cancel() {
    setPassword(NO_PASSWORD)
    setMessage(null)
    setStep(null)
    opener.current?.focus()
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (step === null || busy) {
      return
    }
    const isPassword = step.action === 'password'
    const problem = isPassword ? passwordProblem(password) : null
    if (problem !== null) {
      setMessage({ kind: 'error', text: problem })
      return
    }
    setBusy(true)
    setMessage(null)
    updateUser(user.id, isPassword ? { password: password.value } : step.changes)
      .then(() => {
        setMessage({ kind: 'done', text: step.done })
        setStep(null)
        // The list may have been read again while the hub was busy.
        const on = latest.current
        setAccepted((earlier) => ({
          on,
          changes: { ...(earlier?.on === on ? earlier.changes : {}), ...step.changes },
        }))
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
        {stepsFor(user, isSelf).map((current) => {
          // While its step is open, the button keeps the words of that step.
          const shown = step?.action === current.action ? step : current
          return (
            <button
              key={shown.action}
              type="button"
              disabled={busy}
              aria-expanded={shown === step}
              onClick={(event) => open(shown, event.currentTarget)}
            >
              {shown.open}
            </button>
          )
        })}
      </div>
      <FormMessage message={message} />
      {step !== null && (
        <form
          key={step.action}
          className="users-step auth-form"
          aria-label={`${step.open}: ${name}`}
          method="post"
          onSubmit={submit}
          onKeyDown={onKeyDown}
        >
          <p>{step.question}</p>
          {step.action === 'password' && (
            <>
              <UsernameHint username={name} />
              <NewPasswordFields
                id={`user-${user.id}`}
                password={password}
                onChange={setPassword}
                autoFocus
              />
            </>
          )}
          <div className="users-actions">
            {/* Cancel comes first and has the focus: a second Enter changes nothing. */}
            <button type="button" disabled={busy} autoFocus={step.action !== 'password'} onClick={cancel}>
              Cancel
            </button>
            <button type="submit" className="users-confirm" disabled={busy}>
              {step.confirm}
            </button>
          </div>
        </form>
      )}
    </li>
  )
}
