import type { Runbook, RunbookBranch, RunbookStep, RunbookStepResult } from '../data/types'

/** What the person says about a manual step. */
export type Answer = 'pass' | 'fail'

/** Everything known about one walk. Steps without an entry were not looked at. */
export interface Progress {
  results: Readonly<Record<string, RunbookStepResult>>
  /** When each result was made (ISO). */
  times: Readonly<Record<string, string>>
  answers: Readonly<Record<string, Answer>>
  /** Steps that the person chose to go past: broken, or out of time. */
  past: readonly string[]
}

export const NOTHING: Progress = { results: {}, times: {}, answers: {}, past: [] }

export type ShownState = 'pass' | 'warn' | 'fail' | 'partial' | 'not_checked' | 'late' | 'open' | 'not_run'

/** Only `pass` and `warn` may ever read as passed. */
export const STATE_LABEL: Readonly<Record<ShownState, string>> = {
  pass: 'passed',
  warn: 'passed, with a remark',
  fail: 'broken',
  partial: 'only partly checked',
  not_checked: 'not checked',
  late: 'out of time',
  open: 'for you to check',
  not_run: 'not run yet',
}

export function stateOf(step: RunbookStep, progress: Progress): ShownState {
  if (step.manual !== null) {
    return progress.answers[step.id] ?? 'open'
  }
  const result = progress.results[step.id]
  const state = result?.state
  if (result?.late === true && state !== 'fail') {
    return 'late'
  }
  return state === undefined || state === 'manual' ? 'not_run' : state
}

/** The branch of the runbook that the state of a step leads to; null while it is not known. */
function branchOf(step: RunbookStep, progress: Progress): RunbookBranch | null {
  switch (stateOf(step, progress)) {
    case 'pass':
      return step.pass
    case 'warn':
      return step.warn ?? step.pass
    case 'fail':
      return step.fail
    default:
      return null
  }
}

/** What the state of a step says about the problem; null while it is not known. */
export function findingOf(step: RunbookStep, progress: Progress): RunbookBranch['finding'] | null {
  return branchOf(step, progress)?.finding ?? null
}

/** The state in words. */
export function labelOf(step: RunbookStep, progress: Progress): string {
  const state = stateOf(step, progress)
  const finding = findingOf(step, progress)
  if (finding === 'cause' && state !== 'fail') {
    return 'problem here'
  }
  if (step.manual === null || finding === null) {
    return STATE_LABEL[state]
  }
  return finding === 'cause' ? 'problem here' : finding === 'symptom' ? 'problem is further on' : 'fine'
}

/** What the runbook says about the state of a step; null when it says nothing. */
export function explanation(step: RunbookStep, progress: Progress): string | null {
  switch (stateOf(step, progress)) {
    case 'partial':
      return 'Some of this could not be checked, so it does not count as passed.'
    case 'not_checked':
      return 'The hub cannot check this. Look at it yourself if you can.'
    case 'late':
      return 'The time of the run was up before this was done. Go on from here to check it again.'
    default:
      return branchOf(step, progress)?.text ?? null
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
  const branch = branchOf(step, progress)
  if (branch === null) {
    return step.unknown_next
  }
  return branch === step.fail && progress.past.includes(step.id)
    ? (branch.next ?? following(steps, step.id))
    : branch.next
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
  const where = (step: RunbookStep) => {
    const state = stateOf(step, progress)
    const names = (progress.results[step.id]?.links ?? [])
      .filter((link) => link.state === state)
      .map((link) => link.name)
    return step.manual === null && names.length > 0 ? `${step.title} (${names.join(', ')})` : step.title
  }
  const causes = path.filter((step) => findingOf(step, progress) === 'cause')
  if (causes.length > 0) {
    // The first one on the way, also when the person went past it.
    const [first, ...others] = causes
    const unsure = states.slice(0, path.indexOf(first)).filter((state) => !known(state)).length
    const before =
      unsure === 0
        ? ''
        : ` Before it, ${count(unsure, 'step')} ${unsure === 1 ? 'was' : 'were'} not fully checked.`
    const also = others.length === 0 ? '' : ` Also: ${others.map(where).join('; ')}.`
    return { kind: 'broken', text: `The problem is here: ${where(first)}.${also}${before}` }
  }
  const symptoms = path.filter((step) => findingOf(step, progress) === 'symptom')
  const noted = path.filter((_, place) => states[place] === 'warn').map((step) => step.title)
  const remarks = noted.length === 0 ? '' : ` There is a remark at: ${noted.join(', ')}.`
  const unknown = states.filter((state) => !known(state)).length
  const notRun = states.filter((state) => state === 'not_run' || state === 'late').length
  if (notRun > 0) {
    return {
      kind: 'unfinished',
      text: `${symptoms.length > 0 ? 'The cause is not found yet.' : 'Nothing broken so far.'} ${count(notRun, 'step')} ${notRun === 1 ? 'has' : 'have'} not run yet.${remarks}`,
    }
  }
  if (symptoms.length > 0) {
    const rest =
      unknown === 0 ? '' : ` ${unknown} of ${count(path.length, 'step')} ${unknown === 1 ? 'was' : 'were'} not fully checked.`
    return {
      kind: 'unclear',
      text: `The cause was not found. The problem shows at: ${symptoms.map(where).join('; ')}.${rest}${remarks}`,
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
    const answer = step.manual === null ? null : (branchOf(step, progress)?.answer ?? null)
    const label = answer === null ? labelOf(step, progress) : `"${answer}", checked by hand`
    const result = progress.results[step.id]
    const when = progress.times[step.id]
    const head = `${when === undefined ? '' : `${when} `}${step.title}: ${label}`
    // What is broken or was not checked comes first: a long list is cut at its end.
    const links = [...(result?.links ?? [])]
      .sort((a, b) => LINK_ORDER[a.state] - LINK_ORDER[b.state])
      .map((link) => `${link.name}: ${link.state === 'not_checked' ? 'not checked, ' : ''}${link.detail}`)
    return joined([head, ...(result?.note == null ? [] : [result.note]), ...links])
  })
  return [joined([`Runbook "${runbook.title}": ${verdictOf(runbook, progress).text}`]), ...steps]
}

const LINK_ORDER = { fail: 0, not_checked: 1, warn: 2, pass: 3 } as const

/** The parts in one line of a case, with a count of those that did not fit. */
function joined(parts: readonly string[]): string {
  const clean = parts.map((part) => part.replace(/\s+/g, ' ').slice(0, CASE_LINE - 20))
  for (let kept = clean.length; kept > 1; kept -= 1) {
    const left = clean.length - kept
    const line = [...clean.slice(0, kept), ...(left > 0 ? [`and ${left} more`] : [])].join(' | ')
    if (line.length <= CASE_LINE) {
      return line
    }
  }
  return clean.length > 1 ? `${clean[0]} | and ${clean.length - 1} more` : clean[0]
}
