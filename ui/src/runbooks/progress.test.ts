import { describe, expect, it } from 'vitest'

import type { Runbook, RunbookStepResult } from '../data/types'
import fixture from '../test/fixtures/runbooks.json'
import { caseLines, NOTHING, pathOf, STATE_LABEL, stateOf, verdictOf, type Progress } from './progress'

const RUNBOOK = fixture.detail as unknown as Runbook
const IDS = RUNBOOK.steps.map((step) => step.id)

/** Progress in which the hub's steps have the given states; the others passed. */
function progress(states: Record<string, RunbookStepResult['state']>, more: Partial<Progress> = {}): Progress {
  const results = Object.fromEntries(
    RUNBOOK.steps
      .filter((step) => step.manual === null)
      .map((step) => {
        const state = states[step.id] ?? 'pass'
        return [step.id, { id: step.id, state, text: null, next: null, links: [] }]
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
      'Broken here: Name lookup. Before it, 1 step was not fully checked.',
    )
    const past = { ...broken, past: ['name'] }
    expect(pathOf(RUNBOOK.steps, past).map((step) => step.id)).toEqual(IDS)
    expect(verdictOf(RUNBOOK, past).text).toContain('What it depends on')
  })

  it('takes the answer of the person for a manual step', () => {
    const answered = { ...NOTHING, answers: { client: 'fail' as const } }
    expect(verdictOf(RUNBOOK, answered).text).toBe('Broken here: Your own device.')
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
    expect(lines[1]).toBe('Your own device: fine, checked by hand')
    expect(lines).toContain('Reverse proxy: not checked')
    expect(lines.every((line) => line.length <= 1000 && !line.includes('\n'))).toBe(true)
  })
})
