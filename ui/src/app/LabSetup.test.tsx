import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { PAGE_MS } from '../api/refresh'
import type { AdapterInstance } from '../api/types'
import { goTo, liveHub } from '../test/hub'
import { answer, VIEWER } from '../test/session'
import { App } from './App'
import { HIDDEN_KEY, SETUP_COMMAND } from './LabSetup'

function instance(adapter: string, name: string, reason: string | null = null): AdapterInstance {
  return {
    key: `${adapter}:x`,
    adapter,
    adapter_name: name,
    instance: 'x',
    version: '0.1.0',
    category: [],
    capabilities: ['health'],
    health: {
      status: reason === null ? 'up' : 'down',
      reason,
      checked_at: '2027-01-01T00:00:00Z',
    },
  }
}

const PROXMOX = instance('proxmox', 'Proxmox VE')
const HOME = instance('homeassistant', 'Home Assistant')
const FRIGATE = instance('frigate', 'Frigate NVR')

const note = () => screen.findByRole('region', { name: 'Your lab' })

beforeEach(() => {
  window.localStorage.clear()
  goTo('#/')
})

afterEach(() => {
  vi.unstubAllGlobals()
})

it('says how to begin when nothing is connected, and cannot be hidden then', async () => {
  liveHub({ '/api/services': [], '/api/instances': [] })
  render(<App />)

  const region = await note()
  expect(region.textContent).toContain('No service is connected yet')
  expect(region.textContent).toContain('Proxmox VE, Home Assistant, Frigate')
  expect(region.textContent).toContain(SETUP_COMMAND)
  expect(within(region).queryByRole('button')).toBeNull()
})

it.each(['#/services', '#/topology'])('an empty %s page says what to do next', async (hash) => {
  goTo(hash)
  liveHub({
    '/api/services': [],
    '/api/topology': { nodes: [], edges: [] },
    '/api/instances': [PROXMOX, HOME, FRIGATE],
  })
  render(<App />)

  const region = await note()
  expect(region.textContent).toContain('choose which ones to show')
  expect(region.textContent).toContain(SETUP_COMMAND)
})

it('names a service that does not answer, with the reason as plain text', async () => {
  liveHub({ '/api/instances': [PROXMOX, HOME, instance('frigate', '<b>NVR</b>', 'auth_failed')] })
  render(<App />)

  const region = await note()
  expect(region.textContent).toContain('<b>NVR</b> (frigate:x) needs attention')
  expect(region.textContent).toContain('could not log in')
  expect(region.textContent).not.toContain('Not connected yet')
})

it('a service that is not wanted can be hidden, until another one is missing', async () => {
  const user = userEvent.setup()
  liveHub({ '/api/instances': [PROXMOX, HOME] })
  const first = render(<App />)
  expect((await note()).textContent).toContain('Not connected yet: Frigate.')

  await user.click(screen.getByRole('button', { name: 'I do not need it' }))
  expect(screen.queryByRole('region', { name: 'Your lab' })).toBeNull()
  expect(document.activeElement).toBe(document.querySelector('main'))
  expect(window.localStorage.getItem(HIDDEN_KEY)).toBe('Frigate')
  first.unmount()

  liveHub({ '/api/instances': [PROXMOX] })
  render(<App />)
  expect((await note()).textContent).toContain('Home Assistant, Frigate')
})

it('shows nothing when all is well, nor in demo mode', async () => {
  const live = liveHub({ '/api/instances': [PROXMOX, HOME, FRIGATE] })
  const first = render(<App />)
  await waitFor(() => expect(live.mock.calls.map(([path]) => path)).toContain('/api/instances'))
  await screen.findByText('LIVE')
  expect(screen.queryByText('Your lab')).toBeNull()
  first.unmount()

  const demo = liveHub({
    '/api/health': { status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 },
  })
  render(<App />)
  await screen.findByText('DEMO')
  expect(screen.queryByText('Your lab')).toBeNull()
  expect(demo.mock.calls.map(([path]) => path)).not.toContain('/api/instances')
})

it('tells a viewer to ask an admin', async () => {
  liveHub({ '/api/instances': [PROXMOX] }, VIEWER)
  render(<App />)
  const region = await note()
  expect(region.textContent).toContain('Ask an admin')
  expect(region.textContent).not.toContain(SETUP_COMMAND)
})

it('follows the services by itself, with the refresh of the pages', async () => {
  vi.useFakeTimers()
  try {
    let list = [PROXMOX, HOME, instance('frigate', 'Frigate NVR', 'auth_failed')]
    liveHub({ '/api/instances': () => answer(list) })
    render(<App />)
    await act(() => vi.advanceTimersByTimeAsync(10))
    expect(screen.getByRole('region', { name: 'Your lab' }).textContent).toContain('needs attention')

    list = [PROXMOX, HOME, FRIGATE]
    await act(() => vi.advanceTimersByTimeAsync(PAGE_MS))
    expect(screen.queryByText(/needs attention/)).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})
