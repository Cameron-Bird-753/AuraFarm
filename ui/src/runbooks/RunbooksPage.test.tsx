import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ServiceDetail, ServiceSummary, Topology } from '../api/types'
import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import topology from '../test/fixtures/topology.json'
import { withSession } from '../test/session'
import { buildSteps, currentIndex } from './cantReach'

function jsonResponse(body: unknown): Response {
  return { ok: true, status: 200, statusText: '', json: async () => body } as unknown as Response
}

const SERVICES = services as unknown as ServiceSummary[]

const MEDIA_DETAIL = {
  ...services.find((service) => service.id === 'media'),
  dependencies: [
    { id: 'media-share', name: 'Media share', health_status: 'degraded' },
    { id: 'dns', name: 'DNS', health_status: 'up' },
  ],
} as unknown as ServiceDetail

function stubApi(mode: 'demo' | 'live'): void {
  const answers: Record<string, unknown> = {
    '/api/health': { status: 'ok', version: '0.1.0', mode, contract: 1 },
    '/api/services': services,
    '/api/topology': topology,
    '/api/services/media': MEDIA_DETAIL,
  }
  vi.stubGlobal(
    'fetch',
    withSession(async (input: unknown, init?: RequestInit) => {
      const path = String(input)
      if (path === '/api/checks') {
        const sent = JSON.parse(String(init?.body)) as { kind: string; service: string }
        return jsonResponse({ ...sent, port: null, outcome: 'pass', detail: 'ok', duration_ms: 3 })
      }
      if (path in answers) {
        return jsonResponse(answers[path])
      }
      throw new TypeError(`unexpected fetch: ${path}`)
    }),
  )
}

beforeEach(() => {
  window.history.replaceState(null, '', '#/runbooks')
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('buildSteps', () => {
  const steps = buildSteps(MEDIA_DETAIL, topology as Topology, SERVICES)

  it('has the nine steps in order', () => {
    expect(steps.map((step) => step.title)).toEqual([
      'Client',
      'Gateway',
      'DNS',
      'Firewall',
      'Reverse proxy',
      'Host',
      'VM or container',
      'App',
      'Storage',
    ])
  })

  it('takes targets from the service detail and topology', () => {
    const byId = Object.fromEntries(steps.map((step) => [step.id, step]))
    expect(byId.host.target).toBe('pve2')
    expect(byId.dns.target).toBe('Media server')
    expect(byId.storage.target).toBe('Media share')
    expect(byId.gateway.skipped).toBe(true)
    expect(byId.firewall.target).toBe('opnsense')
    expect(byId.app.target).toBe('Media server')
  })

  it('skips steps that have nothing in the inventory', () => {
    const byId = Object.fromEntries(steps.map((step) => [step.id, step]))
    expect(byId.proxy.skipped).toBe(true)
    expect(byId.gateway.target).toBeNull()
    expect(byId.client.skipped).toBe(false)
  })

  it('finds the current step', () => {
    expect(currentIndex(steps, {})).toBe(0)
    // the gateway step is skipped (not in this inventory), so DNS is next
    expect(currentIndex(steps, { client: 'pass' })).toBe(2)
    expect(currentIndex(steps, { client: 'pass', dns: 'pass' })).toBe(3)
    expect(currentIndex(steps, { client: 'pass', dns: 'pass', firewall: 'pass' })).toBe(5)
    expect(currentIndex(steps, { client: 'fail' })).toBe(0)
  })
})

describe('Runbooks page', () => {
  it('lists the built-in runbook and the sample ones in demo mode', async () => {
    stubApi('demo')
    render(<App />)

    expect((await screen.findAllByText("Can't reach a service")).length).toBeGreaterThan(0)
    expect(await screen.findByText('Storage pool degraded')).toBeDefined()
    expect(await screen.findByText('sample data')).toBeDefined()
  })

  it('keeps only the built-in runbook in live mode, with the TODO', async () => {
    stubApi('live')
    render(<App />)

    expect(await screen.findByText('No other runbooks yet.')).toBeDefined()
    expect(screen.queryByText('Storage pool degraded')).toBeNull()
    expect(screen.getByText('TODO: needs /api/runbooks')).toBeDefined()
    expect(screen.queryByText('sample data')).toBeNull()
  })

  it('walks the steps and stops at the first fail', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await screen.findByRole('option', { name: 'Media server' })
    await user.selectOptions(screen.getByLabelText('Service'), 'media')
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByText(/Host · pve2/)).toBeDefined()
    expect(screen.getAllByText('skipped: not in inventory').length).toBeGreaterThanOrEqual(2)

    // Only the first step can be worked on.
    const pass = () => screen.getAllByRole('button', { name: 'Mark pass' }) as HTMLButtonElement[]
    expect(pass().map((button) => button.disabled).slice(0, 3)).toEqual([false, true, true])

    await user.click(pass()[0])
    await user.click(pass()[1])
    const fail = screen.getAllByRole('button', { name: 'Mark fail' })
    await user.click(fail[2])
    expect(screen.getByText('Marked fail: likely cause here')).toBeDefined()
    // Later steps stay disabled while the walk is stopped.
    expect(pass().slice(3).every((button) => button.disabled)).toBe(true)

    // Passing the failed step lets the walk go on.
    await user.click(pass()[2])
    expect(screen.queryByText('Marked fail: likely cause here')).toBeNull()
    expect(pass()[3].disabled).toBe(false)
  })

  it('runs a step on an inventory service, in live mode too', async () => {
    const user = userEvent.setup()
    stubApi('live')
    render(<App />)

    await screen.findByRole('option', { name: 'Media server' })
    await user.selectOptions(screen.getByLabelText('Service'), 'media')
    await user.click(screen.getByRole('button', { name: 'Start' }))
    await screen.findByText(/Host · pve2/)
    await user.click(screen.getAllByRole('button', { name: 'Mark pass' })[0])
    await user.click(screen.getAllByRole('button', { name: 'Run' })[0])
    expect(await screen.findByText('pass: ok')).toBeDefined()
    const calls = vi.mocked(fetch).mock.calls.filter((call) => call[0] === '/api/checks')
    expect(calls.map((call) => JSON.parse(String(call[1]?.body)))).toEqual([
      { kind: 'dns', service: 'media' },
    ])
    expect(screen.getByText('TODO: needs raw sockets or a subprocess')).toBeDefined()
  })

  it('gives no Run button to a step without an inventory service', () => {
    const steps = buildSteps(MEDIA_DETAIL, topology as Topology, SERVICES)
    const byId = Object.fromEntries(steps.map((step) => [step.id, step]))
    expect(byId.firewall.check).toBeNull()
    expect(byId.dns).toMatchObject({ check: 'dns', service: 'media' })
    expect(byId.host).toMatchObject({ check: 'port', service: 'media' })
    expect(byId.storage).toMatchObject({ check: 'port', service: 'media-share' })
  })

  it('drops the walk when another service is chosen', async () => {
    const user = userEvent.setup()
    stubApi('demo')
    render(<App />)

    await screen.findByRole('option', { name: 'Media server' })
    await user.selectOptions(screen.getByLabelText('Service'), 'media')
    await user.click(screen.getByRole('button', { name: 'Start' }))
    await screen.findByText('Walking the chain for Media server.')
    await user.selectOptions(screen.getByLabelText('Service'), 'dns')
    expect(screen.queryByText('Walking the chain for Media server.')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Mark pass' })).toBeNull()
  })
})
