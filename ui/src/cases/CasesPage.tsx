import { useState } from 'react'

import { TodoBadge } from '../app/TodoBadge'
import { getCases } from '../data'
import { useFeatureData } from '../data/useFeatureData'
import './cases.css'

/** Case history: list and detail. Sample cases in demo mode; read-only. */
export function CasesPage() {
  const { result, error } = useFeatureData(getCases)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const cases = result?.data ?? []
  const selected = cases.find((item) => item.id === selectedId) ?? null

  return (
    <div className="cases">
      <div className="cases-toolbar">
        <button type="button" disabled>
          New case
        </button>
        <TodoBadge needs="cases store" id="cases-store" />
      </div>
      {error !== null && <p role="alert">Could not load cases: {error}</p>}
      {result === null && error === null && <p className="cases-note">Loading cases…</p>}
      {result !== null && cases.length === 0 && <p className="cases-note">No cases yet.</p>}
      {cases.length > 0 && (
        <div className="cases-layout">
          <ul className="cases-list" aria-label="Cases">
            {cases.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  className="cases-item"
                  aria-pressed={item.id === selectedId}
                  onClick={() => setSelectedId(item.id)}
                >
                  <span className="cases-title">{item.title}</span>
                  <span className="cases-note">
                    {item.service} · {item.status} · {item.opened}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <section className="cases-detail" aria-label="Case detail">
            {selected === null ? (
              <p className="cases-note">Select a case to see its details.</p>
            ) : (
              <>
                <h3>{selected.title}</h3>
                <dl>
                  <dt>Service</dt>
                  <dd>{selected.service}</dd>
                  <dt>Opened</dt>
                  <dd>{selected.opened}</dd>
                  <dt>Status</dt>
                  <dd>{selected.status}</dd>
                  <dt>Linked checks</dt>
                  <dd>
                    {selected.checks.length === 0 ? (
                      'None'
                    ) : (
                      <ul>
                        {selected.checks.map((check) => (
                          <li key={check}>{check}</li>
                        ))}
                      </ul>
                    )}
                  </dd>
                </dl>
              </>
            )}
          </section>
        </div>
      )}
    </div>
  )
}
