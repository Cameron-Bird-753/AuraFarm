import { useEffect, useRef, useState } from 'react'

import type { ServiceSummary } from '../api/types'
import { useWriteLimit, WriteLimit } from '../auth/limits'
import { runRunbook } from '../data'
import type { Runbook, RunbookLink, RunbookStep } from '../data/types'
import { SaveToCase } from './SaveToCase'
import {
  caseLines,
  explanation,
  findingOf,
  following,
  labelOf,
  NOTHING,
  pathOf,
  stateOf,
  stopsHere,
  verdictOf,
  type Answer,
  type Progress,
} from './progress'

const LINK_LABEL: Readonly<Record<RunbookLink['state'], string>> = {
  pass: 'passed',
  warn: 'remark',
  fail: 'broken',
  not_checked: 'not checked',
}

/** What is being run: everything, from a step on, or one step. */
type Running = { start: string | null; only: boolean }

/** One runbook for one service. Mount it again (`key`) for another runbook or service. */
export function Walk({ runbook, service }: { runbook: Runbook; service: ServiceSummary | null }) {
  const canWrite = useWriteLimit() === null
  const [progress, setProgress] = useState<Progress>(NOTHING)
  const [running, setRunning] = useState<Running | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const [timedOut, setTimedOut] = useState(false)
  const request = useRef<AbortController | null>(null)
  const list = useRef<HTMLOListElement>(null)
  useEffect(() => () => request.current?.abort(), [])

  const { steps } = runbook
  const path = pathOf(steps, progress)
  const verdict = verdictOf(runbook, progress)
  const ran = Object.keys(progress.results).length > 0
  // Where the walk can go on: the first step on the way that has not run, once something has.
  const canGoOn = (step: RunbookStep) => {
    const state = stateOf(step, progress)
    return state === 'not_run' || (state === 'late' && !progress.past.includes(step.id))
  }
  const frontier = ran ? path.find(canGoOn) : undefined
  const stopped = path.some((step) => stopsHere(step, progress))

  function run(start: string | null, only: boolean) {
    if (running !== null || service === null || !canWrite) {
      return
    }
    const controller = new AbortController()
    request.current = controller
    setRunning({ start, only })
    setFailure(null)
    setTimedOut(false)
    const from = start === null ? {} : only ? { step: start } : { start }
    runRunbook(runbook.id, { service: service.id, ...from }, controller.signal)
      .then((answer) => {
        if (controller.signal.aborted) {
          return
        }
        const checked = answer.steps.filter((step) => step.state !== 'manual')
        setProgress((previous) => {
          // A fresh walk; what the person found by hand still counts. The old results stay
          // until now, so that a run that fails loses nothing.
          const current = start === null ? { ...NOTHING, answers: previous.answers } : previous
          return {
          ...current,
          results: { ...current.results, ...Object.fromEntries(checked.map((step) => [step.id, step])) },
          times: {
            ...current.times,
            ...Object.fromEntries(checked.map((step) => [step.id, answer.checked_at])),
          },
          }
        })
        setTimedOut(answer.timed_out)
        setRunning(null)
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setFailure(error instanceof Error ? error.message : String(error))
          setRunning(null)
        }
      })
  }

  /** The button that was pressed goes away, so the keyboard goes on at the step. */
  function goTo(id: string) {
    list.current?.querySelector<HTMLElement>(`[data-step="${id}"]`)?.focus()
  }

  function goPast(step: RunbookStep) {
    const next = following(steps, step.id)
    setProgress((current) => ({ ...current, past: [...current.past, step.id] }))
    if (next !== null) {
      goTo(next)
      run(next, false)
    }
  }

  function answer(step: RunbookStep, value: Answer) {
    setProgress((current) => ({ ...current, answers: { ...current.answers, [step.id]: value } }))
  }

  function startOver() {
    request.current?.abort()
    setRunning(null)
    setFailure(null)
    setTimedOut(false)
    setProgress(NOTHING)
  }

  const isRunning = (step: RunbookStep) => {
    if (running === null || step.manual !== null) {
      return false
    }
    if (running.only) {
      return running.start === step.id
    }
    const from = steps.findIndex((item) => item.id === running.start)
    return steps.indexOf(step) >= from
  }

  const busy = running !== null
  const runnable = canWrite && service !== null
  return (
    <>
      <WriteLimit />
      <div className="runbook-buttons">
        <button
          type="button"
          className="runbook-main"
          disabled={!runnable}
          aria-disabled={busy}
          onClick={() => run(null, false)}
        >
          {busy ? 'Running…' : ran ? 'Run all again' : 'Run the checks'}
        </button>
        <button type="button" disabled={!busy && !ran && verdict.kind === 'none'} onClick={startOver}>
          Start over
        </button>
      </div>
      {!canWrite && (
        <p className="runbook-note">You can still follow the steps that you check by hand.</p>
      )}
      <div className="runbook-verdict" data-kind={busy ? 'running' : verdict.kind} role="status">
        {busy && <p>The hub is checking. This takes up to 30 seconds.</p>}
        {!busy && verdict.kind !== 'none' && <p className="runbook-verdict-text">{verdict.text}</p>}
        {!busy && timedOut && <p>The time for this run was up. Go on from the step that says so.</p>}
        {!busy && (verdict.kind === 'clear' || verdict.kind === 'unclear') && <p>{runbook.finish}</p>}
      </div>
      {failure !== null && (
        <p role="alert" className="runbook-note">
          Could not run the checks: {failure}
        </p>
      )}
      <ol className="runbook-steps" ref={list}>
        {steps.map((step, index) => {
          const state = stateOf(step, progress)
          const waiting = isRunning(step)
          const text = waiting ? null : explanation(step, progress)
          const onPath = path.includes(step)
          const links = progress.results[step.id]?.links ?? []
          const finding = findingOf(step, progress)
          // The colour follows what the result means, not which button was pressed.
          const look =
            finding === 'cause' ? 'fail' : step.manual === null || finding === null ? state : finding === 'fine' ? 'pass' : 'warn'
          const note = progress.results[step.id]?.note ?? null
          return (
            <li
              key={step.id}
              className="runbook-step"
              data-step={step.id}
              data-state={waiting ? 'running' : look}
              data-off={!onPath}
              tabIndex={-1}
              aria-label={`Step ${index + 1}: ${step.title}`}
            >
              <div className="runbook-step-head">
                <h4>
                  {index + 1}. {step.title}
                </h4>
                <span className="pill" data-state={waiting ? 'running' : look}>
                  {waiting ? 'running' : labelOf(step, progress)}
                </span>
              </div>
              <p className="runbook-note">{step.about}</p>
              {step.manual !== null && <p>{step.manual}</p>}
              {!waiting && links.length > 0 && (
                <ul className="runbook-links">
                  {links.map((link, place) => (
                    <li key={place} data-state={link.state}>
                      <strong>
                        {link.name}
                        {link.check === 'port' && link.service !== null && link.port !== null && `, port ${link.port}`}
                      </strong>{' '}
                      <span>{LINK_LABEL[link.state]}</span>: {link.detail}
                    </li>
                  ))}
                </ul>
              )}
              {!waiting && note !== null && <p className="runbook-note">{note}</p>}
              {text !== null && <p className="runbook-text">{text}</p>}
              {!onPath && !busy && (
                <p className="runbook-note">
                  {stopped && index > steps.indexOf(path[path.length - 1])
                    ? 'Not reached: the walk stopped above.'
                    : 'Not needed: the results lead past this step.'}
                </p>
              )}
              <div className="runbook-buttons">
                {step.manual === null ? (
                  <button
                    type="button"
                    disabled={!runnable}
                    aria-disabled={busy}
                    aria-label={`${state === 'not_run' ? 'Run this step' : 'Run again'}: ${step.title}`}
                    onClick={() => run(step.id, true)}
                  >
                    {state === 'not_run' ? 'Run this step' : 'Run again'}
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      aria-pressed={state === 'pass'}
                      aria-label={`${step.pass.answer}: ${step.title}`}
                      onClick={() => answer(step, 'pass')}
                    >
                      {step.pass.answer}
                    </button>
                    <button
                      type="button"
                      aria-pressed={state === 'fail'}
                      aria-label={`${step.fail.answer}: ${step.title}`}
                      onClick={() => answer(step, 'fail')}
                    >
                      {step.fail.answer}
                    </button>
                  </>
                )}
                {!busy && onPath && (stopsHere(step, progress) || (frontier === step && state === 'late')) && index + 1 < steps.length && (
                  <button type="button" onClick={() => goPast(step)}>
                    Go on past this
                  </button>
                )}
                {!busy && frontier === step && runnable && (
                  <button
                    type="button"
                    onClick={() => {
                      goTo(step.id)
                      run(step.id, false)
                    }}
                  >
                    Go on from here
                  </button>
                )}
              </div>
            </li>
          )
        })}
      </ol>
      {service !== null && verdict.kind !== 'none' && (
        <SaveToCase
          title={runbook.title}
          summary={verdict.text}
          lines={caseLines(runbook, progress)}
          service={service}
          busy={busy}
        />
      )}
    </>
  )
}
