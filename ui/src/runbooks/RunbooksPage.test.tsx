import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import type { SessionUser } from '../api/types'
import fixture from '../test/fixtures/runbooks.json'
import services from '../test/fixtures/services.json'
import { failing, goTo, liveHub, never } from '../test/hub'
import { answer, VIEWER } from '../test/session'

const DETAIL = '/api/runbooks/cant-reach-service'
const RUN = `${DETAIL}/run`

const CASE = {
  id: 7,
  title: 'Media is gone',
  service: 'media',
  status: 'open',
  symptoms: '',
  root_cause: '',
  resolution: '',
  opened_at: '2027-01-01T09:00:00Z',
  resolved_at: null,
  checks: ['an older line'],
}

interface Sent {
  service: string
  start?: string
  step?: string
}

/** The recorded answers of the demo hub for the media server. */
function runs(init?: RequestInit): Response {
  const sent = JSON.parse(String(init?.body)) as Sent
  return answer(
    sent.step === 'name' ? fixture.name : sent.start === undefined ? fixture.stopped : fixture.past,
  )
}

async function open(replies: Parameters<typeof liveHub>[0] = {}, who?: SessionUser) {
  const user = userEvent.setup()
  const hub = liveHub(
    {
      '/api/runbooks': fixture.list,
      [DETAIL]: fixture.detail,
      [RUN]: runs,
      '/api/cases?limit=200&status=open': [CASE],
      ...replies,
    },
    who,
  )
  render(<App />)
  await screen.findByRole('option', { name: 'Media server' })
  await user.selectOptions(screen.getByLabelText('Service'), 'media')
  const sent = (path: string, method: string) =>
    hub.mock.calls
      .filter((call) => call[0] === path && call[1]?.method === method)
      .map((call) => JSON.parse(String(call[1]?.body)) as Record<string, unknown>)
  return { user, sent }
}

const step = (title: string) =>
  within(screen.getByRole('listitem', { name: new RegExp(`^Step \\d+: ${title}$`) }))
const click = (user: ReturnType<typeof userEvent.setup>, name: string | RegExp) =>
  user.click(screen.getByRole('button', { name }))

beforeEach(() => goTo('#/runbooks'))
afterEach(() => vi.unstubAllGlobals())

describe('Runbooks page', () => {
  it('shows every step before anything ran, without a TODO or sample data', async () => {
    await open()

    expect(screen.getAllByRole('listitem', { name: /^Step/ })).toHaveLength(8)
    expect(step('Name lookup').getByText('not run yet')).toBeDefined()
    expect(step('Your own device').getByText('for you to check')).toBeDefined()
    expect(screen.queryByText(/TODO/)).toBeNull()
    expect(screen.queryByText('sample data')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Save to case' })).toBeNull()
  })

  it('stops at the first broken link, and goes on past it', async () => {
    const { user, sent } = await open()
    await click(user, 'Run the checks')

    expect(await screen.findByText(/^The problem is here: Name lookup \(Media server\)\./)).toBeDefined()
    expect(step('Name lookup').getByText(/No answer/)).toBeDefined()
    expect(step('Reverse proxy').getByText('Not reached: the walk stopped above.')).toBeDefined()

    await click(user, 'Go on past this')
    expect(document.activeElement).toBe(screen.getByRole('listitem', { name: /Reverse proxy/ }))
    expect(await step('What it depends on').findByText('passed, with a remark')).toBeDefined()
    expect(step('Reverse proxy').getByText('not checked', { selector: '.pill' })).toBeDefined()
    expect(screen.queryByText(/Not reached/)).toBeNull()
    expect(sent(RUN, 'POST')).toEqual([{ service: 'media' }, { service: 'media', start: 'proxy' }])
  })

  it('runs one step again and keeps the others', async () => {
    const { user, sent } = await open()
    await click(user, 'Run the checks')
    await screen.findByText(/^The problem is here/)
    await click(user, 'Run again: Name lookup')

    await vi.waitFor(() => expect(sent(RUN, 'POST')).toHaveLength(2))
    expect(sent(RUN, 'POST')[1]).toEqual({ service: 'media', step: 'name' })
    expect(step('DNS server').getByText('passed', { selector: '.pill' })).toBeDefined()
  })

  it('offers to go on after a broken step was repaired', async () => {
    const repaired = structuredClone(fixture.name)
    repaired.steps[0].state = 'pass'
    const { user, sent } = await open({
      [RUN]: (init?: RequestInit) =>
        String(init?.body).includes('"step"') ? answer(repaired) : runs(init),
    })
    await click(user, 'Run the checks')
    await screen.findByText(/^The problem is here/)
    await click(user, 'Run again: Name lookup')
    expect(await screen.findByText(/^Nothing broken so far/)).toBeDefined()
    await user.click(step('Reverse proxy').getByRole('button', { name: 'Go on from here' }))

    expect(sent(RUN, 'POST').at(-1)).toEqual({ service: 'media', start: 'proxy' })
  })

  it('does not send a second run while one is going on', async () => {
    const { user, sent } = await open({ [RUN]: never })
    await click(user, 'Run the checks')
    expect(screen.getByText(/The hub is checking/)).toBeDefined()
    await click(user, 'Running…')
    await click(user, 'Run this step: DNS server')

    expect(sent(RUN, 'POST')).toHaveLength(1)
    await click(user, 'Start over')
    expect(screen.queryByText(/The hub is checking/)).toBeNull()
  })

  it('says why a run failed and when it ran out of time', async () => {
    const late = structuredClone(fixture.stopped)
    late.timed_out = true
    late.steps = late.steps.slice(0, 2)
    let busy = true
    const { user } = await open({
      [RUN]: () =>
        busy ? answer({ detail: 'other runbooks are running; try again in a moment' }, 429) : answer(late),
    })
    await click(user, 'Run the checks')
    expect((await screen.findByRole('alert')).textContent).toContain('try again in a moment')
    busy = false
    await click(user, 'Run the checks')

    expect(await screen.findByText(/The time for this run was up/)).toBeDefined()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(step('Name lookup').getByRole('button', { name: 'Go on from here' })).toBeDefined()
  })

  it('keeps the results when running all again fails', async () => {
    let fails = false
    const { user } = await open({
      [RUN]: (init?: RequestInit) => (fails ? answer({ detail: 'busy' }, 429) : runs(init)),
    })
    await click(user, 'Run the checks')
    await screen.findByText(/^The problem is here/)
    fails = true
    await click(user, 'Run all again')

    expect((await screen.findByRole('alert')).textContent).toContain('busy')
    expect(screen.getByText(/^The problem is here: Name lookup/)).toBeDefined()
    expect(step('DNS server').getByText('passed', { selector: '.pill' })).toBeDefined()
  })

  it('names the port that was asked and what was left out', async () => {
    const { user } = await open({ [RUN]: () => answer(fixture.past) })
    await click(user, 'Run the checks')

    expect(await screen.findByText('Media server, port 8096')).toBeDefined()
    expect(step('What it depends on').getByText(/^Left out.*: DNS$/)).toBeDefined()
  })

  it('forgets the walk when another service is chosen', async () => {
    const { user } = await open()
    await click(user, 'Run the checks')
    await screen.findByText(/^The problem is here/)
    await user.selectOptions(screen.getByLabelText('Service'), 'docs')

    expect(screen.queryByText(/^The problem is here/)).toBeNull()
  })

  it('lets a viewer follow the manual steps only', async () => {
    const { user } = await open({}, VIEWER)
    const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement

    expect(button('Run the checks').disabled).toBe(true)
    expect(button('Run this step: DNS server').disabled).toBe(true)
    await click(user, 'Nothing opens: Your own device')
    expect(screen.getByText('The problem is here: Your own device.')).toBeDefined()
    expect(button('Save to case').disabled).toBe(true)
  })

  it('shows text from the hub as plain text', async () => {
    const nasty = structuredClone(fixture.stopped)
    nasty.steps[2].links[0].detail = '<img src=x onerror=alert(1)>'
    const { user } = await open({ [RUN]: () => answer(nasty) })
    await click(user, 'Run the checks')

    expect(await screen.findByText(/<img src=x/)).toBeDefined()
    expect(document.querySelector('.runbook-run img')).toBeNull()
  })
})

describe('Saving a walk', () => {
  it('opens a new case with the verdict and every step', async () => {
    const { user, sent } = await open({ '/api/cases': () => answer({ ...CASE, id: 8 }, 201) })
    await click(user, 'Run the checks')
    await screen.findByText(/^The problem is here/)
    await click(user, 'Save to case')

    expect(await screen.findByText(/Saved in case 8/)).toBeDefined()
    const [body] = sent('/api/cases', 'POST') as { title: string; service: string; checks: string[] }[]
    expect(body).toMatchObject({ title: "I can't reach a service: Media server", service: 'media' })
    expect(body.checks).toHaveLength(4)
    expect(body.checks[1]).toBe('Your own device: for you to check')
    expect(body.checks[3]).toMatch(/Name lookup: broken \| Media server: No answer$/)

    // The same walk is not saved twice by accident.
    await click(user, 'Save to case')
    expect(sent('/api/cases', 'POST')).toHaveLength(1)
    await user.selectOptions(screen.getByLabelText('Save to'), '7')
    await user.selectOptions(screen.getByLabelText('Save to'), '')
    await click(user, 'Save to case')
    expect(sent('/api/cases', 'POST')).toHaveLength(1)
  })

  it('adds to an open case without losing lines added meanwhile', async () => {
    const now = { ...CASE, checks: ['an older line', 'added by somebody'] }
    const { user, sent } = await open({ '/api/cases/7': () => answer(now) })
    await click(user, 'Run the checks')
    await screen.findByRole('option', { name: 'case 7: Media is gone' })
    await user.selectOptions(screen.getByLabelText('Save to'), '7')
    await click(user, 'Save to case')

    expect(await screen.findByText(/Saved in case 7/)).toBeDefined()
    const [body] = sent('/api/cases/7', 'PATCH') as { checks: string[] }[]
    expect(Object.keys(body)).toEqual(['checks'])
    expect(body.checks.slice(0, 2)).toEqual(now.checks)
    expect(body.checks).toHaveLength(6)
  })

  it('refuses a case that is full, and says so', async () => {
    const full = { ...CASE, checks: Array.from({ length: 48 }, () => 'x') }
    const { user, sent } = await open({ '/api/cases/7': full })
    await click(user, 'Run the checks')
    await screen.findByRole('option', { name: 'case 7: Media is gone' })
    await user.selectOptions(screen.getByLabelText('Save to'), '7')
    await click(user, 'Save to case')

    expect((await screen.findByRole('alert')).textContent).toContain('no room for 4 more lines')
    expect(sent('/api/cases/7', 'PATCH')).toHaveLength(0)
  })
})

describe('What the page can load', () => {
  it('names the files that were left out', async () => {
    await open({
      '/api/runbooks': { ...fixture.list, errors: [{ file: 'mine.yaml', message: 'step 1.shell: unknown field' }] },
    })
    expect(screen.getByText('mine.yaml')).toBeDefined()
    expect(screen.getByText(/step 1.shell: unknown field/)).toBeDefined()
  })

  it('says that there are no runbooks', async () => {
    liveHub({ '/api/runbooks': { runbooks: [], errors: [] } })
    render(<App />)
    expect(await screen.findByText(/^No runbooks\./)).toBeDefined()
  })

  it('shows the steps without services, and reads the services again', async () => {
    const user = userEvent.setup()
    const { state, reply } = failing(services, () => answer({}, 500))
    liveHub({ '/api/runbooks': fixture.list, [DETAIL]: fixture.detail, '/api/services': reply })
    render(<App />)
    const retry = await screen.findByRole('button', { name: 'Retry: services' })
    const run = () => screen.getByRole('button', { name: 'Run the checks' }) as HTMLButtonElement
    expect(screen.getByRole('option', { name: 'Not loaded' })).toBeDefined()
    expect(run().disabled).toBe(true)
    state.broken = false
    await user.click(retry)
    expect(await screen.findByRole('option', { name: 'DNS' })).toBeDefined()
    expect(run().disabled).toBe(false)
  })

  it('reads a runbook again after an error', async () => {
    const user = userEvent.setup()
    const { state, reply } = failing(fixture.detail, () => answer({}, 500))
    liveHub({ '/api/runbooks': fixture.list, [DETAIL]: reply })
    render(<App />)
    const retry = await screen.findByRole('button', { name: 'Retry: the runbook' })
    state.broken = false
    await user.click(retry)
    expect(await screen.findByRole('button', { name: 'Run the checks' })).toBeDefined()
  })
})
