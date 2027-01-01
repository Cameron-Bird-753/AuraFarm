/** A new password and its repeat, as the forms that set one hold them. */
export interface NewPassword {
  value: string
  repeat: string
}

export const NO_PASSWORD: NewPassword = { value: '', repeat: '' }

/** What the hub would refuse, or a typo; null when the password can be sent. */
export function passwordProblem({ value, repeat }: NewPassword): string | null {
  const length = [...value].length
  if (length < 12 || length > 128) {
    return 'The new password needs 12 to 128 characters'
  }
  return value === repeat ? null : 'The two new passwords are not the same'
}

/** The two fields for a new password. `id` keeps the field ids apart when a page has several. */
export function NewPasswordFields({
  id,
  password,
  onChange,
  autoFocus = false,
}: {
  id: string
  autoFocus?: boolean
  password: NewPassword
  onChange: (password: NewPassword) => void
}) {
  return (
    <>
      <label htmlFor={`${id}-new`}>New password</label>
      <input
        id={`${id}-new`}
        type="password"
        autoComplete="new-password"
        autoFocus={autoFocus}
        aria-describedby={`${id}-hint`}
        required
        value={password.value}
        onChange={(event) => onChange({ ...password, value: event.target.value })}
      />
      <p className="auth-hint" id={`${id}-hint`}>
        12 to 128 characters
      </p>
      <label htmlFor={`${id}-repeat`}>Repeat new password</label>
      <input
        id={`${id}-repeat`}
        type="password"
        autoComplete="new-password"
        required
        value={password.repeat}
        onChange={(event) => onChange({ ...password, repeat: event.target.value })}
      />
    </>
  )
}
