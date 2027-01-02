import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { HealthStatus } from '../api/types'
import { App } from '../app/App'
import { healthKey } from '../services/HealthBadge'
import { firstProblemIndex } from '../services/ServiceDetailPanel'
import runbooks from '../test/fixtures/runbooks.json'
import topology from '../test/fixtures/topology.json'
import { failing, goTo, liveHub, never } from '../test/hub'
import { answer } from '../test/session'

beforeEach(() => {
  window.localStorage.clear()
  goTo('#/')
})
afterEach(() => vi.unstubAllGlobals())

const broken = () => answer({ detail: 'broken' }, 500)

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

describe('The service of a runbook', () => {
  const RUNBOOK = {
    '/api/runbooks': runbooks.list,
    '/api/runbooks/cant-reach-service': runbooks.detail,
  }

  it('tells loading services from an inventory without services', async () => {
    liveHub({ ...RUNBOOK, '/api/services': never })
    goTo('#/runbooks')
    const { unmount } = render(<App />)
    expect(await screen.findByRole('option', { name: 'Loading…' })).toBeDefined()
    unmount()
    liveHub({ ...RUNBOOK, '/api/services': [] })
    render(<App />)
    expect(await screen.findByRole('option', { name: 'No services in the inventory' })).toBeDefined()
  })
})
