import { useEffect, useState } from 'react'

import { getJson } from '../api/client'
import type { Discovery, DiscoveryEntity } from '../api/types'
import { LabSetup, SETUP_COMMAND } from '../app/LabSetup'
import { LoadError } from '../app/LoadError'
import { useHubMode } from '../data/useHubMode'
import { reasonText } from '../services/reasons'
import './discovery.css'

type LoadState =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; discovery: Discovery }

interface KindGroup {
  kind: string
  entities: DiscoveryEntity[]
}

/** Title of the section listing entities no inventory item names. */
const NEW_TITLE = 'Found by adapters, not in the inventory'

/**
 * Group `new` entities by kind. Kinds are sorted by name; entities keep their
 * API order, which is already sorted by id.
 */
function groupByKind(entities: DiscoveryEntity[]): KindGroup[] {
  const groups = new Map<string, DiscoveryEntity[]>()
  for (const entity of entities) {
    const group = groups.get(entity.kind)
    if (group === undefined) {
      groups.set(entity.kind, [entity])
    } else {
      group.push(entity)
    }
  }
  return [...groups.entries()]
    .map(([kind, items]) => ({ kind, entities: items }))
    .sort((left, right) => left.kind.localeCompare(right.kind))
}

/** An API time as short local text; a value that is not a date is shown as-is. */
function formatTime(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString()
}

/**
 * The discovery screen: load `GET /api/discovery` once on mount (abort on
 * unmount) and show what the adapters found next to what the inventory lists.
 * API text is plain text only, and the page never changes the YAML.
 */
export function DiscoveryPage() {
  const [reloadKey, setReloadKey] = useState(0)
  const [load, setLoad] = useState<LoadState>({ state: 'loading' })
  const live = useHubMode() === 'live'

  useEffect(() => {
    const controller = new AbortController()
    setLoad({ state: 'loading' })
    getJson<Discovery>('/api/discovery', controller.signal)
      .then((discovery) => {
        if (!controller.signal.aborted) {
          setLoad({ state: 'ready', discovery })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          const message = error instanceof Error ? error.message : String(error)
          setLoad({ state: 'error', message })
        }
      })
    return () => {
      controller.abort()
    }
  }, [reloadKey])

  function reload() {
    setReloadKey((key) => key + 1)
  }

  if (load.state === 'loading') {
    return <p className="discovery-state">Loading discovery…</p>
  }

  if (load.state === 'error') {
    return <LoadError what="discovery" message={load.message} onRetry={reload} />
  }

  const discovery = load.discovery
  const groups = groupByKind(discovery.new)

  return (
    <div className="discovery-page">
      <div className="discovery-toolbar">
        <p className="discovery-meta">
          Checked{' '}
          <time dateTime={discovery.checked_at}>{formatTime(discovery.checked_at)}</time>
          <span className="discovery-matched">Matched: {discovery.matched}</span>
        </p>
        {/* Pressing it replaces the page with a loading text: take the focus back after that. */}
        <button type="button" autoFocus={reloadKey > 0} onClick={reload}>
          Run again
        </button>
      </div>
      <p className="discovery-proposals">
        Proposals only: the inventory YAML is never changed by the hub.
      </p>
      {live && discovery.new.length > 0 && (
        <p className="discovery-proposals">
          To add machines and cameras from this list, run <code>{SETUP_COMMAND}</code> on the
          hub&apos;s computer.
        </p>
      )}
      <LabSetup />

      <section className="discovery-section" aria-labelledby="discovery-new-title">
        <h3 id="discovery-new-title">{NEW_TITLE}</h3>
        {groups.length === 0 ? (
          <p className="discovery-none">None</p>
        ) : (
          groups.map((group) => (
            <div className="discovery-group" key={group.kind}>
              <h4 className="discovery-group-title">{group.kind}</h4>
              <ul className="discovery-list">
                {group.entities.map((entity) => (
                  <li className="discovery-row" key={entity.id}>
                    <span className="discovery-name">{entity.name}</span>
                    <span className="discovery-field">id: {entity.id}</span>
                    <span className="discovery-field">instance: {entity.instance}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))
        )}
      </section>

      <section className="discovery-section" aria-labelledby="discovery-missing-title">
        <h3 id="discovery-missing-title">In the inventory, not found</h3>
        {discovery.missing.length === 0 ? (
          <p className="discovery-none">None</p>
        ) : (
          <ul className="discovery-list">
            {discovery.missing.map((entry) => (
              <li className="discovery-row" key={entry.item}>
                <span className="discovery-name">{entry.item}</span>
                <span className="discovery-field">entity: {entry.entity}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="discovery-section" aria-labelledby="discovery-errors-title">
        <h3 id="discovery-errors-title">Adapters that could not be read</h3>
        {discovery.errors.length === 0 ? (
          <p className="discovery-none">None</p>
        ) : (
          <ul className="discovery-list">
            {discovery.errors.map((entry) => (
              <li className="discovery-row" key={entry.instance}>
                <span className="discovery-name">{entry.instance}</span>
                <span className="discovery-field">reason: {reasonText(entry.reason)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
