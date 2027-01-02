/** What each error code of an adapter means for the owner, and what to check. */
const MEANING: ReadonlyMap<string, string> = new Map([
  ['timeout', 'it did not answer in time; check that it is running and not overloaded'],
  ['unreachable', 'the hub cannot connect; check the address, port, certificate and firewall'],
  ['auth_failed', 'the hub could not log in; check the token or password and its permissions'],
  ['rate_limited', 'it wants fewer requests; wait a few minutes'],
  ['unsupported_version', 'its version is unknown or too old for this adapter'],
  ['degraded', 'it answers, but reports a problem'],
])

/** `auth_failed` or `auth_failed: HTTP 401` with its meaning; other text as it is. */
export function reasonText(reason: string): string {
  if (reason === 'switched_off') {
    return 'switched off'
  }
  const meaning = MEANING.get(reason.split(':')[0])
  return meaning === undefined ? reason : `${reason} (${meaning})`
}
