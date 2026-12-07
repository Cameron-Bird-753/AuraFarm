import { useEffect, useState } from 'react'

/** Prefix of the URL hash that names the open service. */
const SERVICE_HASH_PREFIX = '#/service/'

/** The page the URL hash names. Unknown hashes show the Services page. */
export type HashRoute =
  | { page: 'services'; serviceId: string | null }
  | { page: 'topology' }
  | { page: 'discovery' }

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
 * Parse a URL hash into a route. `#/topology` and `#/discovery` are their own
 * pages; `#/`, `#/service/<id>` and every unknown (or empty) hash are Services.
 */
export function parseHash(hash: string): HashRoute {
  if (hash === '#/topology') {
    return { page: 'topology' }
  }
  if (hash === '#/discovery') {
    return { page: 'discovery' }
  }
  return { page: 'services', serviceId: serviceIdFromHash(hash) }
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
