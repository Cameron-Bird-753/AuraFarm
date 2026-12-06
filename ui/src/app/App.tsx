import { useEffect, useState } from 'react'

import { getJson } from '../api/client'
import type { HubHealth } from '../api/types'
import { ServicesPage } from '../services/ServicesPage'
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

export function App() {
  const [status, setStatus] = useState<HubStatus>({ state: 'checking' })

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
        <p className="hub-status" data-state={status.state}>
          {hubStatusText(status)}
        </p>
      </header>
      <main className="app-main">
        <h2>Services</h2>
        <ServicesPage />
      </main>
    </div>
  )
}
