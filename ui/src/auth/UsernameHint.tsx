/**
 * Tells a password manager whose password a form sets. Nobody else meets it:
 * `hidden` takes it off the page, out of the Tab order and away from screen readers.
 */
export function UsernameHint({ username }: { username: string }) {
  return (
    <input type="text" name="username" autoComplete="username" value={username} readOnly hidden />
  )
}
