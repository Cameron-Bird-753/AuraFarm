import { useState } from 'react'

import type { AdapterInstance } from '../api/types'
import { PAGE_MS } from '../api/refresh'
import { useApi } from '../api/useApi'
import { useWriteLimit } from '../auth/limits'
import { useHubState } from '../data/useHubMode'
import { reasonText } from '../services/reasons'

/** What setup can connect (docs/architecture/first-run-spec.md section 3). */
const SERVICES: ReadonlyMap<string, string> = new Map([
  ['proxmox', 'Proxmox VE'],
  ['homeassistant', 'Home Assistant'],
  ['frigate', 'Frigate'],
])

export const SETUP_COMMAND = '.\\start-aurafarm.ps1 -Setup'

/** localStorage key: the services the person does not want to be reminded of. */
export const HIDDEN_KEY = 'aurafarm.not-connected-hidden'

function loadHidden(): string {
  try {
    return window.localStorage.getItem(HIDDEN_KEY) ?? ''
  } catch {
    return ''
  }
}

/** How to run setup, or whom to ask. */
function HowTo({ does }: { does: string }) {
  if (useWriteLimit() === 'viewer') {
    return <p>Ask an admin: setup on the hub&apos;s computer {does}.</p>
  }
  return (
    <p>
      Setup {does}. On the hub&apos;s computer, stop AuraFarm (Ctrl+C) and run{' '}
      <code>{SETUP_COMMAND}</code> in its folder.
    </p>
  )
}

function Note({ instances, empty }: { instances: AdapterInstance[]; empty: boolean }) {
  const [hidden, setHidden] = useState(loadHidden)
  const connected = new Set(instances.map((instance) => instance.adapter))
  const missing = [...SERVICES].filter(([id]) => !connected.has(id)).map(([, name]) => name)
  const failing = instances.filter((instance) => instance.health.status !== 'up')
  const nothing = instances.length === 0
  const showMissing = missing.length > 0 && (nothing || hidden !== missing.join(','))
  if (!showMissing && failing.length === 0 && !empty) {
    return null
  }

  function hide() {
    const names = missing.join(',')
    document.querySelector('main')?.focus()
    setHidden(names)
    try {
      window.localStorage.setItem(HIDDEN_KEY, names)
    } catch {
      // Storage may be full or blocked: hidden for this page view only.
    }
  }

  return (
    <section className="lab-note" aria-labelledby="lab-note-title">
      <h3 id="lab-note-title">Your lab</h3>
      {failing.length > 0 && (
        <>
          <ul>
            {failing.map(({ key, adapter_name, health }) => (
              <li key={key}>
                <strong>{adapter_name}</strong> ({key}) needs attention:{' '}
                {reasonText(health.reason ?? health.status)}
              </li>
            ))}
          </ul>
          <HowTo does="tests each connection, says what is wrong and lets you correct it" />
        </>
      )}
      {showMissing && (
        <>
          <p>
            {nothing ? 'No service is connected yet. You can connect' : 'Not connected yet:'}{' '}
            {missing.join(', ')}.
          </p>
          {failing.length === 0 && (
            <HowTo does="asks for the address and the login, and adds what it finds" />
          )}
          {!nothing && (
            <button type="button" onClick={hide}>
              I do not need {missing.length === 1 ? 'it' : 'these'}
            </button>
          )}
        </>
      )}
      {empty && failing.length === 0 && !showMissing && (
        <HowTo does="lists your machines and lets you choose which ones to show here" />
      )}
    </section>
  )
}

function LiveNote({ empty }: { empty: boolean }) {
  const instances = useApi<AdapterInstance[]>('/api/instances', PAGE_MS)
  // While it loads or fails nothing is claimed; Settings shows that error.
  return instances.state === 'ready' ? <Note instances={instances.data} empty={empty} /> : null
}

/**
 * In live mode: which services are missing or failing, and the next step.
 * Nothing in demo mode, or when all is well. `empty` says that the page around it has nothing to show.
 */
export function LabSetup({ empty = false }: { empty?: boolean }) {
  const hub = useHubState()
  return hub.state === 'up' && hub.health.mode === 'live' ? <LiveNote empty={empty} /> : null
}
