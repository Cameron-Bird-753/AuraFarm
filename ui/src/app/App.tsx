import { useEffect, useState } from 'react'

import { getJson } from '../api/client'
import type { HubHealth } from '../api/types'
import { DiscoveryPage } from '../discovery/DiscoveryPage'
import { ServicesPage } from '../services/ServicesPage'
import { TopologyPage } from '../topology/TopologyPage'
import { useHashRoute, type HashRoute } from './useHashRoute'
import './app.css'

type HubStatus =
  | { state: 'checking' }
  | { state: 'up'; version: string; mode: string }
  | { state: 'down' }

function hubStatusText(status: HubStatus): string {
  switch (status.state) {
    case 'checking':
      return 'Checking hub…'
    case 'up':
      return `Hub ${status.version} · ${status.mode} mode`
    case 'down':
      return 'Hub unreachable'
  }
}

/** The header links, in order, with the page each one shows. */
const NAV_LINKS: readonly { page: HashRoute['page']; label: string; href: string }[] = [
  { page: 'services', label: 'Services', href: '#/' },
  { page: 'topology', label: 'Topology', href: '#/topology' },
  { page: 'discovery', label: 'Discovery', href: '#/discovery' },
]

function Page({ route }: { route: HashRoute }) {
  switch (route.page) {
    case 'services':
      return (
        <>
          <h2>Services</h2>
          <ServicesPage />
        </>
      )
    case 'topology':
      return (
        <>
          <h2>Topology</h2>
          <TopologyPage />
        </>
      )
    case 'discovery':
      return (
        <>
          <h2>Discovery</h2>
          <DiscoveryPage />
        </>
      )
  }
}

export function App() {
  const [status, setStatus] = useState<HubStatus>({ state: 'checking' })
  const route = useHashRoute()

  useEffect(() => {
    const controller = new AbortController()
    getJson<HubHealth>('/api/health', controller.signal)
      .then((health) => {
        if (!controller.signal.aborted) {
          setStatus({ state: 'up', version: health.version, mode: health.mode })
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setStatus({ state: 'down' })
        }
      })
    return () => {
      controller.abort()
    }
  }, [])

  return (
    <div className="app">
      <header className="app-header">
        <h1 className="app-title">AuraFarm</h1>
        <nav className="app-nav" aria-label="Main">
          {NAV_LINKS.map((link) => (
            <a
              key={link.page}
              href={link.href}
              aria-current={route.page === link.page ? 'page' : undefined}
            >
              {link.label}
            </a>
          ))}
        </nav>
        <p className="hub-status" data-state={status.state}>
          {hubStatusText(status)}
        </p>
      </header>
      <main className="app-main">
        <Page route={route} />
      </main>
    </div>
  )
}
