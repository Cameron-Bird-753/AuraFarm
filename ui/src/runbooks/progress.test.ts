import { describe, expect, it } from 'vitest'

import type { Runbook, RunbookStepResult } from '../data/types'
import fixture from '../test/fixtures/runbooks.json'
import { caseLines, explanation, labelOf, NOTHING, pathOf, STATE_LABEL, stateOf, verdictOf, type Progress } from './progress'

const RUNBOOK = fixture.detail as unknown as Runbook
const IDS = RUNBOOK.steps.map((step) => step.id)

/** Progress in which the hub's steps have the given states; the others passed. */
function progress(states: Record<string, RunbookStepResult['state']>, more: Partial<Progress> = {}): Progress {
  const results = Object.fromEntries(
    RUNBOOK.steps
      .filter((step) => step.manual === null)
      .map((step) => {
        const state = states[step.id] ?? 'pass'
        return [step.id, { id: step.id, state, text: null, next: null, links: [], note: null, late: false }]
      }),
  )
  return { ...NOTHING, results, ...more }
}

describe('What a walk says', () => {
  it('says nothing before anything was looked at', () => {
    expect(verdictOf(RUNBOOK, NOTHING).kind).toBe('none')
  })

  it('calls it clear only when every step passed, the manual one too', () => {
    expect(verdictOf(RUNBOOK, progress({}, { answers: { client: 'pass' } }))).toEqual({
      kind: 'clear',
      text: 'Nothing broken: all 8 steps passed.',
    })
    expect(verdictOf(RUNBOOK, progress({})).kind).toBe('unclear')
  })

  it('points at a remark even when every step passed', () => {
    const state = progress({ web: 'warn' }, { answers: { client: 'pass' } })
    expect(verdictOf(RUNBOOK, state).text).toBe(
      'Nothing broken: all 8 steps passed. There is a remark at: Its web page.',
    )
  })

  it.each(['not_checked', 'partial'] as const)('counts a step that is %s', (state) => {
    const verdict = verdictOf(RUNBOOK, progress({ proxy: state }, { answers: { client: 'pass' } }))
    expect(verdict.kind).toBe('unclear')
    expect(verdict.text).toBe('Nothing broken found, but 1 of 8 steps was not fully checked.')
  })

  it('never uses the word passed for a step that was not checked', () => {
    for (const state of ['partial', 'not_checked', 'open', 'not_run'] as const) {
      expect(STATE_LABEL[state]).not.toContain('pass')
    }
  })

  it('does not call it good when nothing could be checked', () => {
    const none = Object.fromEntries(IDS.map((id) => [id, 'not_checked' as const]))
    expect(verdictOf(RUNBOOK, progress(none)).kind).toBe('nothing')
  })

  it('stops at a broken step, and goes on when it is passed by', () => {
    const broken = progress({ name: 'fail', needs: 'fail' })
    expect(pathOf(RUNBOOK.steps, broken).map((step) => step.id)).toEqual(['client', 'dns-server', 'name'])
    expect(verdictOf(RUNBOOK, broken).text).toBe(
      'The problem is here: Name lookup. Before it, 1 step was not fully checked.',
    )
    const past = { ...broken, past: ['name'] }
    expect(pathOf(RUNBOOK.steps, past).map((step) => step.id)).toEqual(IDS)
    // The first one stays the finding, also after the person went past it.
    expect(verdictOf(RUNBOOK, past).text).toMatch(/^The problem is here: Name lookup\. Also: What it depends on\./)
  })

  it('takes the answer of the person for a manual step', () => {
    const answered = { ...NOTHING, answers: { client: 'fail' as const } }
    expect(verdictOf(RUNBOOK, answered).text).toBe('The problem is here: Your own device.')
    expect(stateOf(RUNBOOK.steps[0], answered)).toBe('fail')
  })

  it('says that steps are left after a single step', () => {
    const one = { ...NOTHING, results: { name: progress({}).results.name } }
    expect(verdictOf(RUNBOOK, one)).toEqual({
      kind: 'unfinished',
      text: 'Nothing broken so far. 6 steps have not run yet.',
    })
  })

  it('writes case lines that keep "not checked" and stay on one line', () => {
    const state = progress({ proxy: 'not_checked' }, { answers: { client: 'pass' } })
    state.results.name.links.push({
      service: 'media',
      name: 'Media\nserver',
      check: 'dns',
      port: null,
      state: 'pass',
      detail: 'x'.repeat(2000),
      duration_ms: 1,
    })
    const lines = caseLines(RUNBOOK, state)
    expect(lines).toHaveLength(9)
    expect(lines[1]).toBe('Your own device: "Something opens", checked by hand')
    expect(lines).toContain('Reverse proxy: not checked')
    expect(lines.every((line) => line.length <= 1000 && !line.includes('\n'))).toBe(true)
  })
})

const ALL = fixture.details as unknown as Record<string, Runbook>

/** The verdict of every answer, when the hub's steps passed. */
const ANSWERS: [string, string, 'pass' | 'fail', RegExp][] = [
  ['cant-reach-service', 'client', 'pass', /^Nothing broken: all 8 steps/],
  ['cant-reach-service', 'client', 'fail', /^The problem is here: Your own device\./],
  ['slow-service', 'client', 'pass', /^The problem is here: Your own device\./],
  ['slow-service', 'client', 'fail', /^The cause was not found\. The problem shows at: Your own device\./],
  ['slow-service', 'load', 'pass', /^The cause was not found/],
  ['slow-service', 'load', 'fail', /^The problem is here: The load of the machine\./],
  ['page-shows-error', 'browser', 'pass', /^The problem is here: Your browser\./],
  ['page-shows-error', 'browser', 'fail', /^The cause was not found\. The problem shows at: Your browser\./],
  ['page-shows-error', 'log', 'pass', /^The cause was not found\. The problem shows at: The web page\./],
  ['page-shows-error', 'log', 'fail', /^The problem is here: The service's log\./],
  ['certificate-warning', 'clock', 'pass', /^Nothing broken: all 4 steps/],
  ['certificate-warning', 'clock', 'fail', /^The problem is here: The clock of your device\./],
  ['certificate-warning', 'renew', 'pass', /^Nothing broken: .* There is a remark at: The certificate\./],
  ['certificate-warning', 'renew', 'fail', /^The problem is here: The renewal\./],
  ['after-restart', 'try', 'pass', /^Nothing broken: all 6 steps/],
  ['after-restart', 'try', 'fail', /^The problem is here: Try it yourself\./],
]
/** What leads to a manual step that is not on the way when everything passes. */
const LEADS: Record<string, Record<string, RunbookStepResult['state']>> = {
  'page-shows-error log': { page: 'fail' },
  'certificate-warning renew': { certificate: 'warn' },
}

describe('The answers of the shipped runbooks', () => {
  it('are all in the table', () => {
    const manual = Object.values(ALL).flatMap((runbook) =>
      runbook.steps.filter((step) => step.manual !== null).map((step) => `${runbook.id} ${step.id}`),
    )
    expect(new Set(ANSWERS.map(([id, step]) => `${id} ${step}`))).toEqual(new Set(manual))
    expect(ANSWERS).toHaveLength(manual.length * 2)
  })

  it.each(ANSWERS)('%s, %s: %s', (id, stepId, value, expected) => {
    const runbook = ALL[id]
    const states = LEADS[`${id} ${stepId}`] ?? {}
    const results = Object.fromEntries(
      runbook.steps
        .filter((step) => step.manual === null)
        .map((step) => [
          step.id,
          { id: step.id, state: states[step.id] ?? 'pass', text: null, next: null, links: [], note: null, late: false },
        ]),
    )
    // Another manual step before this one got the answer that leads on.
    const before: Progress['answers'] = id === 'slow-service' && stepId === 'load' ? { client: 'fail' } : {}
    const state: Progress = { ...NOTHING, results, answers: { ...before, [stepId]: value } }
    expect(verdictOf(runbook, state).text).toMatch(expected)
  })
})

describe('A stopped service', () => {
  it.each(['cant-reach-service', 'after-restart'])('leads %s to its dependencies, not its page', (id) => {
    const service = ALL[id].steps.find((step) => step.id === 'service')
    expect(service?.fail.next).toBe('needs')
  })
})

describe('A step that ran out of time', () => {
  it('says so, and is where the walk goes on', () => {
    const state = progress({ needs: 'partial' }, { answers: { client: 'pass' } })
    state.results.needs.late = true
    const needs = RUNBOOK.steps[7]
    expect(labelOf(needs, state)).toBe('out of time')
    expect(explanation(needs, state)).toContain('The time of the run was up')
    expect(verdictOf(RUNBOOK, state).kind).toBe('unfinished')
  })
})

describe('A long step in a case', () => {
  it('keeps what was not checked and says how much is missing', () => {
    const state = progress({ needs: 'partial' })
    state.results.needs.links = Array.from({ length: 40 }, (_, place) => ({
      service: 's',
      name: `Service number ${place}`,
      check: 'port' as const,
      port: null,
      state: place === 39 ? ('not_checked' as const) : ('pass' as const),
      detail: 'the inventory lists no port for it',
      duration_ms: 1,
    }))
    const line = caseLines(RUNBOOK, state).at(-1) ?? ''
    expect(line).toContain('Service number 39: not checked, ')
    expect(line).toMatch(/and \d+ more$/)
    expect(line.length).toBeLessThanOrEqual(1000)
  })
})
