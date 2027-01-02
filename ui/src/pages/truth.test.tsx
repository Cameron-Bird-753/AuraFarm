import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { HealthStatus } from '../api/types'
import { App } from '../app/App'
import { healthKey } from '../services/HealthBadge'
import { firstProblemIndex } from '../services/ServiceDetailPanel'
import services from '../test/fixtures/services.json'
import topology from '../test/fixtures/topology.json'
import { failing, goTo, liveHub, never } from '../test/hub'
import { answer } from '../test/session'

beforeEach(() => {
  window.localStorage.clear()
  goTo('#/')
})
afterEach(() => vi.unstubAllGlobals())

const broken = () => answer({ detail: 'broken' }, 500)
const MEDIA = { ...services.find((item) => item.id === 'media'), dependencies: [] }

describe('Dashboard', () => {
  it('does not say "No VLAN" while the topology is loading', async () => {
    const user = userEvent.setup()
    liveHub({ '/api/topology': never })
    render(<App />)
    await screen.findByRole('button', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'VLAN' }))
    expect(screen.queryByRole('heading', { name: 'No VLAN' })).toBeNull()
    expect(screen.getByText('Loading VLANs…')).toBeDefined()
  })

  it('says that the VLANs could not be read, and reads them again', async () => {
    const user = userEvent.setup()
    const { state, reply } = failing(topology, broken)
    liveHub({ '/api/topology': reply })
    render(<App />)
    await screen.findByRole('button', { name: 'DNS' })
    await user.click(screen.getByRole('button', { name: 'VLAN' }))
    expect(screen.queryByRole('heading', { name: 'No VLAN' })).toBeNull()
    state.broken = false
    await user.click(await screen.findByRole('button', { name: 'Retry: VLANs' }))
    expect(await screen.findByRole('heading', { name: 'Users' })).toBeDefined()
  })

  it('says when the discovery numbers are incomplete', async () => {
    liveHub({
      '/api/discovery': { new: [], missing: [], matched: 0, checked_at: '', errors: [{ instance: 'proxmox:home', reason: 'auth_failed' }] },
    })
    render(<App />)
    expect(await screen.findByText('Discovery is incomplete: proxmox:home could not be read.')).toBeDefined()
  })

  it('does not call a pool of unknown size empty', async () => {
    liveHub({
      '/api/resources': { hosts: [], wan: null, errors: [], storage: [{ id: 'a', name: 'nas', host: 'pve', used_bytes: 0, total_bytes: 0 }] },
    })
    render(<App />)
    expect(await screen.findByText('Size not reported, on pve')).toBeDefined()
    expect(screen.queryByText(/0 B of 0 B/)).toBeNull()
  })
})

describe('Health', () => {
  it('shows a state it does not know as unknown', () => {
    expect(healthKey('paused' as HealthStatus)).toBe('unknown')
  })

  it('blames a dependency that is down, not one without a health source', () => {
    const dependency = (health_status: HealthStatus | null) => ({ id: 'x', name: 'x', health_status })
    expect(firstProblemIndex([dependency('up'), dependency(null), dependency('down')])).toBe(2)
    expect(firstProblemIndex([dependency(null)])).toBe(-1)
  })
})

describe("Can't reach a service", () => {
  async function start(replies: Parameters<typeof liveHub>[0]) {
    const user = userEvent.setup()
    liveHub(replies)
    goTo('#/runbooks')
    render(<App />)
    await screen.findByRole('option', { name: 'Media server' })
    await user.selectOptions(screen.getByLabelText('Service'), 'media')
    await user.click(screen.getByRole('button', { name: 'Start' }))
    return user
  }

  it('tells loading services from an inventory without services', async () => {
    liveHub({ '/api/services': never })
    goTo('#/runbooks')
    const { unmount } = render(<App />)
    expect(await screen.findByRole('option', { name: 'Loading…' })).toBeDefined()
    unmount()
    liveHub({ '/api/services': [] })
    render(<App />)
    expect(await screen.findByRole('option', { name: 'No services in the inventory' })).toBeDefined()
  })

  it('does not skip steps because the topology is still loading', async () => {
    await start({ '/api/topology': never, '/api/services/media': MEDIA })
    await vi.waitFor(() => expect(screen.getByText('Loading topology…')).toBeDefined())
    expect(screen.queryByText('skipped: not in inventory')).toBeNull()
  })

  it('offers to read a broken topology again', async () => {
    const { state, reply } = failing(topology, broken)
    const user = await start({ '/api/topology': reply, '/api/services/media': MEDIA })
    const retry = await screen.findByRole('button', { name: 'Retry: topology' })
    expect(screen.queryByText('skipped: not in inventory')).toBeNull()
    state.broken = false
    await user.click(retry)
    expect(await screen.findByText(/Firewall · opnsense/)).toBeDefined()
  })

  it('starts again after an error instead of loading forever', async () => {
    const { state, reply } = failing(MEDIA, broken)
    const user = await start({ '/api/services/media': reply })
    await screen.findByText(/^Could not load the service/)
    state.broken = false
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByText('Walking the chain for Media server.')).toBeDefined()
    expect(screen.queryByText('Loading service…')).toBeNull()
  })

  it('starts the same walk from the beginning', async () => {
    const user = await start({ '/api/services/media': MEDIA })
    await user.click((await screen.findAllByRole('button', { name: 'Mark pass' }))[0])
    expect(screen.getByText('Marked pass')).toBeDefined()
    await user.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByText('Walking the chain for Media server.')).toBeDefined()
    expect(screen.queryByText('Marked pass')).toBeNull()
  })

  it('says why a check could not be run', async () => {
    const user = await start({
      '/api/services/media': MEDIA,
      '/api/checks': () => answer({ detail: 'the inventory has no address and port for this service' }, 422),
    })
    await user.click((await screen.findAllByRole('button', { name: 'Mark pass' }))[0])
    await user.click(screen.getAllByRole('button', { name: 'Run' })[0])
    const steps = within(screen.getByText(/3\. DNS/).closest('li') as HTMLElement)
    expect((await steps.findByRole('alert')).textContent).toContain('no address and port')
  })
})
