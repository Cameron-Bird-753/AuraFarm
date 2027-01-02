import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import type { CaseRecord } from '../data/types'
import services from '../test/fixtures/services.json'
import { withSession } from '../test/session'

const STORED: CaseRecord = {
  id: 1,
  title: 'Docs unreachable',
  service: 'docs',
  status: 'open',
  symptoms: '<b>502</b>',
  root_cause: '',
  resolution: '',
  opened_at: '2026-12-25T10:00:00Z',
  resolved_at: null,
  checks: ['http docs: fail'],
}

interface Call {
  method: string
  path: string
  body: unknown
}

function stubApi(
  mode: 'demo' | 'live',
  options: { refuse?: boolean; broken?: boolean; stored?: CaseRecord } = {},
): Call[] {
  let cases: CaseRecord[] = [options.stored ?? STORED]
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    withSession(async (input: unknown, init?: RequestInit) => {
      const path = String(input)
      const method = init?.method ?? 'GET'
      const body: unknown = typeof init?.body === 'string' ? JSON.parse(init.body) : null
      calls.push({ method, path, body })
      const json = (data: unknown, status = 200) =>
        ({ ok: status < 300, status, statusText: '', json: async () => data }) as Response
      if (path === '/api/health') {
        return json({ status: 'ok', version: '0.1.0', mode, contract: 1 })
      }
      if (path === '/api/services') {
        return json(services)
      }
      if (method !== 'GET' && options.refuse) {
        return json({ detail: 'writes need a loopback Host' }, 403)
      }
      if (method === 'POST' && path === '/api/cases') {
        const created = { ...STORED, ...(body as Partial<CaseRecord>), id: 2 }
        cases = [created, ...cases]
        return json(created, 201)
      }
      if (method === 'PATCH') {
        cases = cases.map((item) => ({ ...item, ...(body as Partial<CaseRecord>) }))
        return json(cases[0])
      }
      if (path.startsWith('/api/cases?') && !options.broken) {
        return json(path.includes('q=nothing') ? [] : cases)
      }
      throw new TypeError(`unexpected fetch: ${path}`)
    }),
  )
  return calls
}

beforeEach(() => window.history.replaceState(null, '', '#/cases'))
afterEach(() => vi.unstubAllGlobals())

describe('Cases page', () => {
  it('lists hub cases and shows the selected one as plain text, in live mode', async () => {
    const user = userEvent.setup()
    stubApi('live')
    const { container } = render(<App />)

    await user.click(await screen.findByRole('button', { name: /Docs unreachable/ }))
    const detail = screen.getByRole('region', { name: 'Case detail' })
    expect(within(detail).getByText('<b>502</b>')).toBeDefined()
    expect(within(detail).getByText('http docs: fail')).toBeDefined()
    expect(container.querySelector('b')).toBeNull()
    expect(screen.queryByText('sample data')).toBeNull()
  })

  it('creates a case', async () => {
    const user = userEvent.setup()
    const calls = stubApi('demo')
    render(<App />)

    await user.click(await screen.findByRole('button', { name: 'New case' }))
    await screen.findByRole('option', { name: 'DNS' })
    await user.type(screen.getByLabelText('Title'), 'DNS slow')
    await user.selectOptions(screen.getByLabelText('Service'), 'dns')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findByRole('heading', { name: 'DNS slow' })).toBeDefined()
    expect(await screen.findByRole('button', { name: /DNS slow/ })).toBeDefined()
    expect(calls.find((call) => call.method === 'POST')?.body).toMatchObject({
      title: 'DNS slow',
      service: 'dns',
      status: 'open',
    })
  })

  it('edits and resolves a case, sending only editable fields', async () => {
    const user = userEvent.setup()
    const calls = stubApi('live')
    render(<App />)

    await user.click(await screen.findByRole('button', { name: /Docs unreachable/ }))
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    await user.type(screen.getByLabelText('Root cause'), 'database')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await user.click(await screen.findByRole('button', { name: 'Resolve' }))

    expect(await screen.findByRole('button', { name: 'Reopen' })).toBeDefined()
    const [edit, resolve] = calls.filter((call) => call.method === 'PATCH')
    expect(edit.path).toBe('/api/cases/1')
    expect(Object.keys(edit.body as object)).not.toContain('id')
    expect(edit.body).toMatchObject({ root_cause: 'database' })
    expect(edit.body).toEqual({ root_cause: 'database' })
    expect(resolve.body).toEqual({ status: 'resolved' })

    await user.click(screen.getByRole('button', { name: 'Reopen' }))
    expect(await screen.findByRole('button', { name: 'Resolve' })).toBeDefined()
    expect(calls.filter((call) => call.method === 'PATCH')[2].body).toEqual({ status: 'open' })
  })

  it('edits a case whose service left the inventory without changing the service', async () => {
    const user = userEvent.setup()
    const calls = stubApi('live', { stored: { ...STORED, service: 'retired' } })
    render(<App />)

    await user.click(await screen.findByRole('button', { name: /Docs unreachable/ }))
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    await screen.findByRole('option', { name: 'retired (not in the inventory)' })
    await user.type(screen.getByLabelText('Linked checks (one per line)'), '{enter}port: pass')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await screen.findByRole('button', { name: 'Edit' })
    expect(calls.find((call) => call.method === 'PATCH')?.body).toEqual({
      checks: ['http docs: fail', 'port: pass'],
    })
  })

  it('says when the cases cannot be loaded', async () => {
    stubApi('live', { broken: true })
    render(<App />)

    expect((await screen.findByRole('alert')).textContent).toContain('Could not load cases')
  })

  it('searches and filters on the hub', async () => {
    const user = userEvent.setup()
    const calls = stubApi('live')
    render(<App />)

    await user.selectOptions(await screen.findByLabelText('Show'), 'open')
    await user.type(screen.getByLabelText('Search'), 'nothing')

    expect(await screen.findByText('No cases match.')).toBeDefined()
    expect(calls.at(-1)?.path).toBe('/api/cases?limit=200&q=nothing&status=open')
  })

  it('shows why a save was refused and keeps the form', async () => {
    const user = userEvent.setup()
    stubApi('live', { refuse: true })
    render(<App />)

    await user.click(await screen.findByRole('button', { name: 'New case' }))
    await screen.findByRole('option', { name: 'DNS' })
    await user.type(screen.getByLabelText('Title'), 'x')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('writes need a loopback Host')
    expect(screen.getByLabelText('Title')).toBeDefined()
  })
})
