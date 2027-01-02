import { useEffect, useState } from 'react'

/** Prefix of the URL hash that names the open service. */
const SERVICE_HASH_PREFIX = '#/service/'
/** Prefix of the URL hash that shows the changes of one guest. */
const CHANGES_HASH_PREFIX = '#/changes/'

/** Pages that have a plain `#/<name>` hash and no parameters. */
export type SimplePage =
  | 'topology'
  | 'discovery'
  | 'backups'
  | 'console'
  | 'runbooks'
  | 'logs'
  | 'cases'
  | 'users'
  | 'settings'
  | 'status'

/** The page the URL hash names. Unknown hashes show the Dashboard. */
export type HashRoute =
  | { page: 'dashboard' }
  | { page: 'services'; serviceId: string | null }
  | { page: 'changes'; guestId: string | null }
  | { page: SimplePage }

const SIMPLE_PAGES: readonly SimplePage[] = [
  'topology',
  'discovery',
  'backups',
  'console',
  'runbooks',
  'logs',
  'cases',
  'users',
  'settings',
  'status',
]

/**
 * The service id in a `#/service/<encoded id>` hash, or null when the hash is
 * not a service hash (or cannot be decoded).
 */
export function serviceIdFromHash(hash: string): string | null {
  return idAfter(SERVICE_HASH_PREFIX, hash)
}

function idAfter(prefix: string, hash: string): string | null {
  if (!hash.startsWith(prefix)) {
    return null
  }
  const encoded = hash.slice(prefix.length)
  if (encoded === '') {
    return null
  }
  try {
    return decodeURIComponent(encoded)
  } catch {
    return null
  }
}

/**
 * Parse a URL hash into a route. `#/services` and `#/service/<id>` are the
 * Services page; `#/changes` and `#/changes/<guest id>` are the Changes page; each name in SIMPLE_PAGES is its own page; `#/`, the empty
 * hash and every unknown hash are the Dashboard.
 */
export function parseHash(hash: string): HashRoute {
  if (hash === '#/services' || hash.startsWith(SERVICE_HASH_PREFIX)) {
    return { page: 'services', serviceId: serviceIdFromHash(hash) }
  }
  if (hash === '#/changes' || hash.startsWith(CHANGES_HASH_PREFIX)) {
    return { page: 'changes', guestId: idAfter(CHANGES_HASH_PREFIX, hash) }
  }
  // What follows a `?` belongs to the page (the Logs page keeps its filters there).
  const [path] = hash.split('?')
  const match = SIMPLE_PAGES.find((page) => path === `#/${page}`)
  if (match !== undefined) {
    return { page: match }
  }
  return { page: 'dashboard' }
}

/** The current hash route; re-renders on `hashchange`. */
export function useHashRoute(): HashRoute {
  const [route, setRoute] = useState<HashRoute>(() => parseHash(window.location.hash))

  useEffect(() => {
    function handleHashChange() {
      setRoute(parseHash(window.location.hash))
    }
    window.addEventListener('hashchange', handleHashChange)
    return () => {
      window.removeEventListener('hashchange', handleHashChange)
    }
  }, [])

  return route
}
