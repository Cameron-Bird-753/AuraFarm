import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PAGE_MS } from '../api/refresh'
import { App } from '../app/App'
import { failing, goTo, liveHub } from '../test/hub'
import { answer, VIEWER } from '../test/session'
import { ageText, durationText, gapText, mergeGaps } from './format'
import type { Backups, Change, Changes, GuestBackup } from './types'

const NOW = '2027-01-01T12:00:00Z'

function guest(name: string, more: Partial<GuestBackup> = {}): GuestBackup {
  return {
    id: `proxmox:pve:vm/${name}`,
    name,
    kind: 'vm',
    node: 'pve',
    instance: 'proxmox:pve',
    template: false,
    services: [],
    job: 'yes',
    state: 'fine',
    last_good: { at: '2027-01-01T02:00:00Z', size_bytes: 1024 ** 3 },
    last_failed: null,
    history_from: '2026-11-01T00:00:00Z',
    ...more,
  }
}

function backups(more: Partial<Backups> = {}): Backups {
  return {
    max_age_days: 8,
    checked_at: NOW,
    guests: [],
    jobs: [],
    job_failures: [],
    storages: [],
    gaps: [],
    errors: [],
    ...more,
  }
}

function change(id: string, more: Partial<Change> = {}): Change {
  return {
    id,
    instance: 'proxmox:pve',
    node: 'pve',
    kind: 'start',
    task: 'qmstart',
    guest: { id: 'proxmox:pve:vm/web', name: 'web' },
    services: [],
    started_at: '2027-01-01T02:00:00Z',
    ended_at: '2027-01-01T02:00:04Z',
    result: 'ok',
    detail: null,
    runs: [],
    ...more,
  }
}

function changes(list: Change[], more: Partial<Changes> = {}): Changes {
  return { changes: list, total: list.length, history: [], gaps: [], errors: [], ...more }
}

function show(hash: string, path: string, body: unknown) {
  liveHub({ [path]: body })
  goTo(hash)
  render(<App />)
}

beforeEach(() => goTo('#/'))
afterEach(() => vi.unstubAllGlobals())

describe('Backups page', () => {
  it('puts what needs care first and explains each state', async () => {
    show(
      '#/backups',
      '/api/backups',
      backups({
        guests: [
          guest('fine', { services: [{ id: 'web', name: 'Web' }] }),
          guest('unknown', { state: 'unknown', last_good: null, history_from: null, job: 'unknown' }),
          guest('none', { state: 'never', last_good: null, job: 'none' }),
          guest('broken', {
            state: 'failed',
            last_failed: { at: '2027-01-01T03:00:00Z', reason: 'disk <b>full</b>' },
          }),
        ],
      }),
    )

    const table = await screen.findByRole('table', { name: 'Backups by guest' })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows.map((row) => within(row).getAllByRole('link')[0].textContent)).toEqual([
      'broken',
      'none',
      'unknown',
      'fine',
    ])
    expect(rows[0].textContent).toContain('disk <b>full</b>')
    expect(rows[1].textContent).toContain('None found')
    expect(rows[1].textContent).toContain('No job')
    expect(rows[2].textContent).toContain('the task history could not be read completely')
    expect(rows[2].textContent).not.toContain('None')
    expect(rows[3].textContent).toContain('10 hours ago')
    expect(rows[3].textContent).toContain('1 GiB')
    expect(within(rows[3]).getByRole('link', { name: 'Web' }).getAttribute('href')).toBe(
      '#/service/web',
    )
    expect(screen.getByText(/Nothing here tests whether it can be restored/)).toBeDefined()
  })

  it('does not say that there are no jobs or guests when it could not look', async () => {
    const gap = { instance: 'proxmox:pve', where: null, reason: 'not_allowed' }
    show(
      '#/backups',
      '/api/backups',
      backups({ gaps: [{ ...gap, area: 'jobs' }, { ...gap, area: 'guests' }] }),
    )

    expect(await screen.findByText('No VMs or containers could be read.')).toBeDefined()
    expect(screen.getByText('Not known: the jobs could not be read.')).toBeDefined()
    expect(screen.queryByText('No backup jobs are set up.')).toBeNull()
  })

  it('reports a job that failed before it reached a guest', async () => {
    const failure = {
      instance: 'proxmox:pve',
      node: 'pve',
      at: '2027-01-01T02:00:00Z',
      reason: 'storage is offline',
    }
    show('#/backups', '/api/backups', backups({ guests: [guest('a')], job_failures: [failure] }))

    expect(await screen.findByText(/storage is offline.*not known which guests/)).toBeDefined()
  })

  it('shows an error with Retry, then the page', async () => {
    const { state, reply } = failing(backups(), () => answer({ detail: 'x' }, 500))
    show('#/backups', '/api/backups', reply)
    const retry = await screen.findByRole('button', { name: 'Retry: backups' })
    state.broken = false
    await userEvent.click(retry)
    expect(await screen.findByText('No backup jobs are set up.')).toBeDefined()
  })

  it('takes the focus back after loading again', async () => {
    show('#/backups', '/api/backups', backups())
    await userEvent.click(await screen.findByRole('button', { name: 'Load again' }))
    const button = await screen.findByRole('button', { name: 'Load again' })
    expect(document.activeElement).toBe(button)
  })

  it('is open to a viewer', async () => {
    liveHub({ '/api/backups': backups() }, VIEWER)
    goTo('#/backups')
    render(<App />)
    expect(await screen.findByText('No backup jobs are set up.')).toBeDefined()
    expect(screen.getByRole('link', { name: /Backups/ })).toBeDefined()
  })
})

describe('Changes page', () => {
  const job = change('job', {
    kind: 'backup',
    task: 'vzdump',
    guest: null,
    result: 'failed',
    detail: 'job errors',
    runs: [
      {
        guest: { id: 'proxmox:pve:vm/web', name: 'web' },
        services: [],
        started_at: '2027-01-01T02:00:00Z',
        ended_at: '2027-01-01T02:10:00Z',
        result: 'ok',
        detail: null,
      },
      {
        guest: { id: 'proxmox:pve:vm/db', name: 'db' },
        services: [],
        started_at: '2027-01-01T02:10:00Z',
        ended_at: '2027-01-01T02:11:00Z',
        result: 'failed',
        detail: 'disk full',
      },
    ],
  })
  const start = change('start')
  const gone = change('gone', { guest: { id: null, name: 'vm 104' }, result: 'warning' })

  it('shows the whole lab and filters by kind and failures', async () => {
    const user = userEvent.setup()
    show('#/changes', '/api/changes', changes([start, job, gone]))

    expect(await screen.findByText(/3 changes, newest first/)).toBeDefined()
    expect(screen.getByText('Backup job')).toBeDefined()
    await user.click(screen.getByLabelText('Only failures'))
    expect(screen.getByText(/1 change, newest first/)).toBeDefined()
    await user.click(screen.getByLabelText('Only failures'))
    await user.selectOptions(screen.getByLabelText('Kind'), 'start')
    expect(screen.getByText(/2 changes, newest first/)).toBeDefined()
  })

  it('shows for one guest what the job did to that guest', async () => {
    const user = userEvent.setup()
    show('#/changes', '/api/changes', changes([start, job]))

    await user.selectOptions(await screen.findByLabelText('Guest'), 'db')
    expect(await screen.findByText(/1 change, newest first/)).toBeDefined()
    expect(screen.getByText(/took 1 min: disk full/)).toBeDefined()
    expect(window.location.hash).toBe('#/changes/proxmox%3Apve%3Avm%2Fdb')

    await user.selectOptions(screen.getByLabelText('Guest'), 'web')
    expect(await screen.findByText(/2 changes, newest first/)).toBeDefined()
    expect(screen.queryByText('Failed')).toBeNull()
  })

  it('does not call an unread history empty', async () => {
    const gap = { instance: 'proxmox:pve', area: 'tasks', where: 'pve', reason: 'not_allowed' }
    show('#/changes', '/api/changes', changes([], { gaps: [gap as never] }))

    expect(await screen.findByText(/Nothing to show, but not everything could be read/)).toBeDefined()
    expect(screen.getByText(/sees only its own tasks/)).toBeDefined()
  })
})

describe('texts', () => {
  it.each([
    ['2027-01-01T11:30:00Z', 'less than an hour ago'],
    ['2027-01-01T11:00:00Z', '1 hour ago'],
    ['2026-12-30T13:00:00Z', '47 hours ago'],
    ['2026-12-30T12:00:00Z', '2 days ago'],
  ])('age of %s', (at, text) => {
    expect(ageText(at, NOW)).toBe(text)
  })

  it('names a backup log that is not understood', () => {
    const gap = { instance: 'i', area: 'logs', where: 'pve', reason: 'unexpected_format' } as const
    expect(gapText(gap)).toContain('A backup log on pve has an unexpected format')
  })

  it('names backups that cannot be tied to their files or tasks', () => {
    const gap = { instance: 'i', area: 'files', where: 'nas' } as const
    expect(gapText({ ...gap, reason: 'not_listed' })).toContain('not in the list (nas)')
    expect(gapText({ ...gap, reason: 'no_task' })).toContain('they do not count')
  })

  it('says the same gap once, with every place', () => {
    const gap = { instance: 'i', area: 'files', reason: 'not_allowed' } as const
    const merged = mergeGaps([{ ...gap, where: 'nas' }, { ...gap, where: 'usb' }])
    expect(merged).toEqual([{ ...gap, where: 'nas, usb' }])
  })

  it('durations', () => {
    expect(durationText('2027-01-01T00:00:00Z', '2027-01-01T00:00:03Z')).toBe('3 s')
    expect(durationText('2027-01-01T00:00:00Z', '2027-01-01T02:05:00Z')).toBe('2 h 5 min')
  })

  it('hidden files do not ask for a stronger token', () => {
    const text = gapText({ instance: 'i', area: 'files', where: 'nas', reason: 'not_allowed' })
    expect(text).toContain('You do not need to change the token')
  })
})

describe('Both pages', () => {
  afterEach(() => vi.useRealTimers())

  it('update themselves, keep the filter, and mark old data when the hub is silent', async () => {
    vi.useFakeTimers()
    let silent = false
    let list = [change('one')]
    const reply = () => (silent ? answer({ detail: 'broken' }, 500) : answer(changes(list)))
    liveHub({ '/api/changes': reply })
    goTo('#/changes')
    render(<App />)
    await act(() => vi.advanceTimersByTimeAsync(10))
    fireEvent.change(screen.getByLabelText('Kind'), { target: { value: 'start' } })

    list = [change('two', { guest: null }), change('one')]
    await act(() => vi.advanceTimersByTimeAsync(PAGE_MS))
    expect(screen.getByText(/2 changes, newest first/)).toBeDefined()
    expect((screen.getByLabelText('Kind') as HTMLSelectElement).value).toBe('start')

    silent = true
    await act(() => vi.advanceTimersByTimeAsync(PAGE_MS))
    expect(screen.getByText(/2 changes, newest first/)).toBeDefined()
    expect(document.querySelector('.old-data')).not.toBeNull()
  })

  it('shows a backup that went wrong since the page was opened', async () => {
    vi.useFakeTimers()
    let state: GuestBackup['state'] = 'fine'
    liveHub({ '/api/backups': () => answer(backups({ guests: [guest('web', { state })] })) })
    goTo('#/backups')
    render(<App />)
    await act(() => vi.advanceTimersByTimeAsync(10))
    const before = document.querySelector('.backups')?.textContent
    state = 'old'
    await act(() => vi.advanceTimersByTimeAsync(PAGE_MS))
    expect(document.querySelector('.backups')?.textContent).not.toBe(before)
  })
})
