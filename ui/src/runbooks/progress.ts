import type { Runbook, RunbookStep, RunbookStepResult } from '../data/types'

/** What the person says about a manual step. */
export type Answer = 'pass' | 'fail'

/** Everything known about one walk. Steps without an entry were not looked at. */
export interface Progress {
  results: Readonly<Record<string, RunbookStepResult>>
  /** When each result was made (ISO). */
  times: Readonly<Record<string, string>>
  answers: Readonly<Record<string, Answer>>
  /** Broken steps the person chose to go past. */
  past: readonly string[]
}

export const NOTHING: Progress = { results: {}, times: {}, answers: {}, past: [] }

export type ShownState = 'pass' | 'warn' | 'fail' | 'partial' | 'not_checked' | 'open' | 'not_run'

/** Only `pass` and `warn` may ever read as passed. */
export const STATE_LABEL: Readonly<Record<ShownState, string>> = {
  pass: 'passed',
  warn: 'passed, with a remark',
  fail: 'broken',
  partial: 'only partly checked',
  not_checked: 'not checked',
  open: 'for you to check',
  not_run: 'not run yet',
}

export function stateOf(step: RunbookStep, progress: Progress): ShownState {
  if (step.manual !== null) {
    return progress.answers[step.id] ?? 'open'
  }
  const state = progress.results[step.id]?.state
  return state === undefined || state === 'manual' ? 'not_run' : state
}

/** What the runbook says about the state of a step; null when it says nothing. */
export function explanation(step: RunbookStep, progress: Progress): string | null {
  switch (stateOf(step, progress)) {
    case 'pass':
      return step.pass.text
    case 'warn':
      return (step.warn ?? step.pass).text
    case 'fail':
      return step.fail.text
    case 'partial':
      return 'Some of this could not be checked, so it does not count as passed.'
    case 'not_checked':
      return 'The hub cannot check this. Look at it yourself if you can.'
    default:
      return null
  }
}

/** The step after `id` in the runbook, or null at the end. */
export function following(steps: readonly RunbookStep[], id: string): string | null {
  const place = steps.findIndex((step) => step.id === id)
  return steps[place + 1]?.id ?? null
}

/** Whether the walk ends at this broken step. */
export function stopsHere(step: RunbookStep, progress: Progress): boolean {
  return (
    stateOf(step, progress) === 'fail' &&
    step.fail.next === null &&
    !progress.past.includes(step.id)
  )
}

function nextOf(steps: readonly RunbookStep[], step: RunbookStep, progress: Progress): string | null {
  switch (stateOf(step, progress)) {
    case 'pass':
      return step.pass.next
    case 'warn':
      return (step.warn ?? step.pass).next
    case 'fail':
      return progress.past.includes(step.id)
        ? (step.fail.next ?? following(steps, step.id))
        : step.fail.next
    default:
      return step.unknown_next
  }
}

/** The steps the results lead along, in order. Later steps only, so it always ends. */
export function pathOf(steps: readonly RunbookStep[], progress: Progress): RunbookStep[] {
  const path: RunbookStep[] = []
  let place = 0
  while (place >= 0 && place < steps.length) {
    const step = steps[place]
    path.push(step)
    const next = nextOf(steps, step, progress)
    const found = steps.findIndex((item) => item.id === next)
    place = found > place ? found : -1
  }
  return path
}

export interface Verdict {
  kind: 'none' | 'broken' | 'unfinished' | 'clear' | 'unclear' | 'nothing'
  /** One or two plain sentences. */
  text: string
}

const count = (many: number, one: string) => `${many} ${one}${many === 1 ? '' : 's'}`

/** What the walk has found so far. What was not checked is always said. */
export function verdictOf(runbook: Runbook, progress: Progress): Verdict {
  const path = pathOf(runbook.steps, progress)
  const states = path.map((step) => stateOf(step, progress))
  if (states.every((state) => state === 'not_run' || state === 'open')) {
    return { kind: 'none', text: '' }
  }
  const known = (state: ShownState) => state === 'pass' || state === 'warn' || state === 'fail'
  const last = states.lastIndexOf('fail')
  if (last !== -1) {
    const step = path[last]
    const names = (progress.results[step.id]?.links ?? [])
      .filter((link) => link.state === 'fail')
      .map((link) => link.name)
    const where = step.manual === null && names.length > 0 ? ` (${names.join(', ')})` : ''
    const unsure = states.slice(0, last).filter((state) => !known(state)).length
    const before =
      unsure === 0 ? '' : ` Before it, ${count(unsure, 'step')} ${unsure === 1 ? 'was' : 'were'} not fully checked.`
    return { kind: 'broken', text: `Broken here: ${step.title}${where}.${before}` }
  }
  const noted = path.filter((_, place) => states[place] === 'warn').map((step) => step.title)
  const remarks = noted.length === 0 ? '' : ` There is a remark at: ${noted.join(', ')}.`
  const unknown = states.filter((state) => !known(state)).length
  const notRun = states.filter((state) => state === 'not_run').length
  if (notRun > 0) {
    return {
      kind: 'unfinished',
      text: `Nothing broken so far. ${count(notRun, 'step')} ${notRun === 1 ? 'has' : 'have'} not run yet.${remarks}`,
    }
  }
  if (unknown === 0) {
    return { kind: 'clear', text: `Nothing broken: all ${count(path.length, 'step')} passed.${remarks}` }
  }
  if (!states.some((state) => known(state) || state === 'partial')) {
    return { kind: 'nothing', text: 'None of the steps could be checked, so this says nothing yet.' }
  }
  return {
    kind: 'unclear',
    text: `Nothing broken found, but ${unknown} of ${count(path.length, 'step')} ${unknown === 1 ? 'was' : 'were'} not fully checked.${remarks}`,
  }
}

/** A case holds at most this many lines, of this many characters. */
export const CASE_LINES = 50
const CASE_LINE = 1000

/** The walk as plain-text lines for a case: the verdict, then every step on the way. */
export function caseLines(runbook: Runbook, progress: Progress): string[] {
  const steps = pathOf(runbook.steps, progress).map((step) => {
    const state = stateOf(step, progress)
    const label =
      step.manual !== null && state !== 'open'
        ? `${state === 'pass' ? 'fine' : 'a problem'}, checked by hand`
        : STATE_LABEL[state]
    const links = (progress.results[step.id]?.links ?? []).map((link) => `${link.name}: ${link.detail}`)
    const when = progress.times[step.id]
    return [`${when === undefined ? '' : `${when} `}${step.title}: ${label}`, ...links].join(' | ')
  })
  return [`Runbook "${runbook.title}": ${verdictOf(runbook, progress).text}`, ...steps].map((line) =>
    line.replace(/\s+/g, ' ').slice(0, CASE_LINE),
  )
}
