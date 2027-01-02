import { useEffect, useState } from 'react'

/** Prefix of the URL hash that names the open service. */
const SERVICE_HASH_PREFIX = '#/service/'

/** Pages that have a plain `#/<name>` hash and no parameters. */
export type SimplePage =
  | 'topology'
  | 'discovery'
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
  | { page: SimplePage }

const SIMPLE_PAGES: readonly SimplePage[] = [
  'topology',
  'discovery',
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
  if (!hash.startsWith(SERVICE_HASH_PREFIX)) {
    return null
  }
  const encoded = hash.slice(SERVICE_HASH_PREFIX.length)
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
 * Services page; each name in SIMPLE_PAGES is its own page; `#/`, the empty
 * hash and every unknown hash are the Dashboard.
 */
export function parseHash(hash: string): HashRoute {
  if (hash === '#/services' || hash.startsWith(SERVICE_HASH_PREFIX)) {
    return { page: 'services', serviceId: serviceIdFromHash(hash) }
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
