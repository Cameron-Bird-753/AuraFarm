import { useCallback, useState } from 'react'

import type { ServiceSummary } from '../api/types'
import { LoadError } from '../app/LoadError'
import { useWriteLimit } from '../auth/limits'
import { createCase, getCase, getCases, updateCase } from '../data'
import type { HubMode } from '../data/types'
import { useFeatureData } from '../data/useFeatureData'
import { CASE_LINES } from './progress'

type Save =
  | { state: 'idle' | 'saving' }
  | { state: 'error'; message: string }

const openCases = (_mode: HubMode, signal: AbortSignal) =>
  getCases({ text: '', status: 'open' }, signal)

/** Saves what the walk found in a new case, or adds it to an open one of the service. */
export function SaveToCase({
  title,
  summary,
  lines,
  service,
  busy,
}: {
  title: string
  summary: string
  lines: string[]
  service: ServiceSummary
  /** A run is going on, so what would be saved is about to change. */
  busy: boolean
}) {
  const canWrite = useWriteLimit() === null
  const [attempt, setAttempt] = useState(0)
  // A new loader reads the list again, so that a case just opened can be chosen.
  const load = useCallback(
    (mode: HubMode, signal: AbortSignal) => {
      void attempt
      return openCases(mode, signal)
    },
    [attempt],
  )
  const { result, error, retry } = useFeatureData(load)
  const [chosen, setChosen] = useState('')
  const [save, setSave] = useState<Save>({ state: 'idle' })
  /** The case that holds an outcome, by choice and lines, so that none is saved twice. */
  const [saved, setSaved] = useState<Readonly<Record<string, number>>>({})
  const cases = (result?.data ?? []).filter((item) => item.service === service.id)
  const text = lines.join('\n')
  const keyOf = (choice: string) => `${choice}\n${text}`
  const savedId = saved[keyOf(chosen)]
  const done = savedId !== undefined

  async function write(): Promise<number> {
    if (chosen === '') {
      const created = await createCase({
        title: `${title}: ${service.name}`.slice(0, 200),
        service: service.id,
        symptoms: summary,
        checks: lines,
      })
      return created.id
    }
    // Read it again: a save replaces all lines, and somebody may have added some.
    const current = await getCase(Number(chosen))
    if (current.checks.length + lines.length > CASE_LINES) {
      throw new Error(`this case has no room for ${lines.length} more lines; open a new case`)
    }
    return (await updateCase(current.id, { checks: [...current.checks, ...lines] })).id
  }

  function submit() {
    if (!canWrite || busy || done || save.state === 'saving') {
      return
    }
    setSave({ state: 'saving' })
    write()
      .then((id) => {
        setSave({ state: 'idle' })
        setSaved((current) => ({ ...current, [keyOf(chosen)]: id, [keyOf(String(id))]: id }))
        setAttempt((count) => count + 1)
      })
      .catch((failure: unknown) =>
        setSave({
          state: 'error',
          message: failure instanceof Error ? failure.message : String(failure),
        }),
      )
  }

  return (
    <div className="runbook-save">
      <label htmlFor="runbook-case">Save to</label>
      <select
        id="runbook-case"
        value={chosen}
        disabled={!canWrite || save.state === 'saving'}
        onChange={(event) => {
          setChosen(event.target.value)
          setSave({ state: 'idle' })
        }}
      >
        <option value="">a new case</option>
        {cases.map((item) => (
          <option key={item.id} value={item.id}>
            case {item.id}: {item.title}
          </option>
        ))}
        {chosen !== '' && !cases.some((item) => String(item.id) === chosen) && (
          <option value={chosen}>case {chosen}</option>
        )}
      </select>
      <button
        type="button"
        disabled={!canWrite}
        aria-disabled={busy || done || save.state === 'saving'}
        onClick={submit}
      >
        {save.state === 'saving' ? 'Saving…' : 'Save to case'}
      </button>
      {error !== null && <LoadError what="open cases" message={error} onRetry={retry} />}
      <p className="runbook-note" role="status">
        {savedId !== undefined && (
          <>
            Saved in case {savedId}. <a href="#/cases">Open Cases</a>
          </>
        )}
      </p>
      {save.state === 'error' && (
        <p className="runbook-note" role="alert">
          Could not save the case: {save.message}
        </p>
      )}
    </div>
  )
}
