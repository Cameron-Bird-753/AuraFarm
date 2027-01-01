import { useState, type FormEvent } from 'react'

import type { UserRole } from '../api/types'
import { failure, FormMessage, type Message } from '../auth/FormMessage'
import { NewPasswordFields, NO_PASSWORD, passwordProblem } from '../auth/NewPassword'
import { createUser } from '../data'

/** The hub's rule for a name (auth-spec.md section 3), after lower-casing. */
const NAME = /^[a-z0-9][a-z0-9._-]{1,31}$/

/** The form that adds a user. */
export function AddUser({ onAdded }: { onAdded: () => void }) {
  const [name, setName] = useState('')
  const [role, setRole] = useState<UserRole>('viewer')
  const [password, setPassword] = useState(NO_PASSWORD)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<Message | null>(null)

  function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) {
      return
    }
    const username = name.trim().toLowerCase()
    const problem = NAME.test(username)
      ? passwordProblem(password)
      : 'A name needs 2 to 32 letters, digits, dots, dashes or underscores, and starts with a letter or digit'
    if (problem !== null) {
      setMessage({ kind: 'error', text: problem })
      return
    }
    setBusy(true)
    setMessage(null)
    createUser({ username, role, password: password.value })
      .then(() => {
        setName('')
        setRole('viewer')
        setMessage({ kind: 'done', text: `Added ${username} as ${role}` })
        onAdded()
      })
      .catch((error: unknown) => setMessage(failure('User not added', error)))
      .finally(() => {
        setPassword(NO_PASSWORD)
        setBusy(false)
      })
  }

  return (
    <section className="auth-panel" aria-labelledby="add-user-title">
      <h3 id="add-user-title">Add user</h3>
      <FormMessage message={message} />
      <form className="auth-form" method="post" onSubmit={submit}>
        <label htmlFor="add-user-name">Name</label>
        <input
          id="add-user-name"
          type="text"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          required
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <label htmlFor="add-user-role">Role</label>
        <select
          id="add-user-role"
          value={role}
          onChange={(event) => setRole(event.target.value as UserRole)}
        >
          <option value="viewer">viewer</option>
          <option value="admin">admin</option>
        </select>
        <NewPasswordFields id="add-user" password={password} onChange={setPassword} />
        <button type="submit" className="auth-primary" disabled={busy}>
          Add user
        </button>
      </form>
    </section>
  )
}
