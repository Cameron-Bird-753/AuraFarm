import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { SampleDataProvider, useShowsSampleData } from '../app/SampleData'
import {
  getCases,
  getChatExample,
  getLogs,
  getResources,
  getRunbooks,
  getStatusTiles,
  getUsers,
  runCheck,
} from './index'
import type { DataResult } from './types'
import { useFeatureData } from './useFeatureData'
import { HubModeProvider, useHubMode } from './useHubMode'

afterEach(() => {
  vi.useRealTimers()
})

const LOADERS: [string, (mode: 'demo' | 'live') => Promise<DataResult<unknown>>][] = [
  ['getResources', getResources],
  ['getLogs', getLogs],
  ['getRunbooks', getRunbooks],
  ['getCases', getCases],
  ['getUsers', getUsers],
  ['getStatusTiles', getStatusTiles],
  ['getChatExample', getChatExample],
]

describe('data functions', () => {
  it.each(LOADERS)('%s returns sample data in demo mode', async (_name, load) => {
    const result = await load('demo')
    expect(result.source).toBe('sample')
  })

  it.each(LOADERS)('%s returns source none and empty data in live mode', async (_name, load) => {
    const result = await load('live')
    expect(result.source).toBe('none')
    const data = result.data as { hosts?: unknown[]; pools?: unknown[]; wan?: unknown }
    if (Array.isArray(result.data)) {
      expect(result.data).toHaveLength(0)
    } else {
      expect(data.hosts).toHaveLength(0)
      expect(data.pools).toHaveLength(0)
      expect(data.wan).toBeNull()
    }
  })

  it('returns the sample data non-empty in demo mode', async () => {
    expect((await getLogs('demo')).data.length).toBeGreaterThan(50)
    expect((await getResources('demo')).data.hosts.length).toBeGreaterThan(0)
    expect((await getResources('demo')).data.hosts[0].cpuHistory).toHaveLength(24)
  })

  it('sorts logs newest first', async () => {
    const { data } = await getLogs('demo')
    for (let index = 1; index < data.length; index += 1) {
      expect(data[index - 1].time >= data[index].time).toBe(true)
    }
  })

  it('uses only demo inventory names', async () => {
    const { data } = await getLogs('demo')
    const hosts = new Set(['pve1', 'pve2', 'opnsense', 'truenas', 'homeassistant'])
    for (const line of data) {
      expect(hosts.has(line.host)).toBe(true)
    }
  })
})

describe('sample content', () => {
  const hosts = ['pve1', 'pve2', 'opnsense', 'truenas', 'homeassistant']
  const services = ['dns', 'media', 'media-share', 'storage', 'docs', 'home', 'firewall']

  it('names only demo inventory hosts and services', async () => {
    const resources = (await getResources('demo')).data
    for (const host of resources.hosts) expect(hosts).toContain(host.id)
    for (const pool of resources.pools) expect(hosts).toContain(pool.host)
    for (const line of (await getLogs('demo')).data) expect(services).toContain(line.service)
    for (const item of (await getCases('demo')).data) expect(services).toContain(item.service)
    for (const tile of (await getStatusTiles('demo')).data) expect(services).toContain(tile.serviceId)
  })

  it('has runbooks, users and a chat example', async () => {
    expect((await getRunbooks('demo')).data.length).toBeGreaterThan(0)
    expect((await getUsers('demo')).data.length).toBeGreaterThan(0)
    expect((await getChatExample('demo')).data.length).toBeGreaterThan(1)
  })

  it('has no IP addresses in log messages', async () => {
    for (const line of (await getLogs('demo')).data) {
      expect(line.message).not.toMatch(/\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b(?<!9\.9\.9\.9)/)
    }
  })
})

describe('runCheck', () => {
  it('resolves in demo mode after 300 to 900 ms', async () => {
    vi.useFakeTimers()
    let done = false
    const promise = runCheck('demo', 'ping', 'pve1').then((result) => {
      done = true
      return result
    })
    await vi.advanceTimersByTimeAsync(299)
    expect(done).toBe(false)
    await vi.advanceTimersByTimeAsync(601)
    const result = await promise
    expect(result.source).toBe('sample')
    expect(['pass', 'warn', 'fail']).toContain(result.data?.outcome)
    expect(result.data?.detail).not.toBe('')
  })

  it('gives the same answer for the same kind and target', async () => {
    vi.useFakeTimers()
    const first = runCheck('demo', 'http', 'dns')
    const second = runCheck('demo', 'http', 'dns')
    await vi.advanceTimersByTimeAsync(900)
    expect((await first).data).toEqual((await second).data)
  })

  it('returns none in live mode without waiting', async () => {
    expect(await runCheck('live', 'ping', 'pve1')).toEqual({ source: 'none', data: null })
  })
})

function Probe() {
  const { result, error } = useFeatureData(getCases)
  const flagged = useShowsSampleData()
  return <p>{`${error !== null ? 'error' : result === null ? 'loading' : result.source}:${flagged ? 'flag' : 'noflag'}`}</p>
}

function stubHealth(mode: string): void {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: '',
      json: async () => ({ status: 'ok', version: '0.1.0', mode, contract: 1 }),
    })),
  )
}

function HubProbe() {
  return <p>{useHubMode()}</p>
}

describe('useHubMode', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('counts an unreachable hub as live and fetches health once', async () => {
    const fetchStub = vi.fn(async () => {
      throw new TypeError('Failed to fetch')
    })
    vi.stubGlobal('fetch', fetchStub)
    render(
      <HubModeProvider>
        <HubProbe />
        <HubProbe />
      </HubModeProvider>,
    )
    expect(screen.getAllByText('live')).toHaveLength(2)
    await vi.waitFor(() => expect(fetchStub).toHaveBeenCalledTimes(1))
    expect(screen.getAllByText('live')).toHaveLength(2)
  })

  it('counts a demo hub as demo', async () => {
    stubHealth('demo')
    render(
      <HubModeProvider>
        <HubProbe />
      </HubModeProvider>,
    )
    expect(await screen.findByText('demo')).toBeDefined()
  })
})

describe('sample data flag', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('is raised while sample data is shown in demo mode', async () => {
    stubHealth('demo')
    render(
      <HubModeProvider>
        <SampleDataProvider>
          <Probe />
        </SampleDataProvider>
      </HubModeProvider>,
    )
    expect(await screen.findByText('sample:flag')).toBeDefined()
  })

  it('is never raised in live mode', async () => {
    stubHealth('live')
    render(
      <HubModeProvider>
        <SampleDataProvider>
          <Probe />
        </SampleDataProvider>
      </HubModeProvider>,
    )
    expect(await screen.findByText('none:noflag')).toBeDefined()
    expect(screen.queryByText('sample:flag')).toBeNull()
  })
})
