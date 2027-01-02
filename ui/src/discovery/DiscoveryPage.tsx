import { useCallback, useRef } from 'react'

import { getJson } from '../api/client'
import type { Discovery, DiscoveryEntity } from '../api/types'
import { LabSetup, SETUP_COMMAND } from '../app/LabSetup'
import { LoadError } from '../app/LoadError'
import { OldData } from '../app/OldData'
import { useLive } from '../data/useLive'
import { useHubMode } from '../data/useHubMode'
import { reasonText } from '../services/reasons'
import './discovery.css'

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
 * The discovery screen: read `GET /api/discovery`, keep it up to date,
 * and show what the adapters found next to what the inventory lists.
 * API text is plain text only, and the page never changes the YAML.
 */
export function DiscoveryPage() {
  const live = useHubMode() === 'live'
  // Only "Run again" makes the hub ask the services; the page itself takes the shared answer.
  const fresh = useRef(false)
  const load = useCallback((signal: AbortSignal) => {
    const path = fresh.current ? '/api/discovery?fresh=true' : '/api/discovery'
    fresh.current = false
    return getJson<Discovery>(path, signal)
  }, [])
  const { data: discovery, error, old, asked, refresh } = useLive(load)

  function runAgain() {
    fresh.current = true
    refresh()
  }

  if (discovery === null && error === null) {
    return <p className="discovery-state">Loading discovery…</p>
  }

  if (discovery === null) {
    return <LoadError what="discovery" message={error?.message ?? ''} onRetry={refresh} />
  }

  const groups = groupByKind(discovery.new)

  return (
    <div className="discovery-page">
      <OldData of={[old]} />
      <div className="discovery-toolbar">
        <p className="discovery-meta">
          Checked{' '}
          <time dateTime={discovery.checked_at}>{formatTime(discovery.checked_at)}</time>
          <span className="discovery-matched">Matched: {discovery.matched}</span>
        </p>
        {/* Not disabled while it runs: that would take the focus away. */}
        <button type="button" aria-disabled={asked} onClick={asked ? undefined : runAgain}>
          Run again
        </button>
        <span className="discovery-meta" role="status">
          {asked && 'Running…'}
        </span>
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
