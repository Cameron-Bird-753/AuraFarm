import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { SampleDataProvider, useShowsSampleData } from '../app/SampleData'
import {
  getChatExample,
  getRunbooks,
  getStatusTiles,
} from './index'
import type { DataResult } from './types'
import { useFeatureData } from './useFeatureData'
import { HubModeProvider, useHubMode } from './useHubMode'

afterEach(() => {
  vi.useRealTimers()
})

const LOADERS: [string, (mode: 'demo' | 'live') => Promise<DataResult<unknown>>][] = [
  ['getRunbooks', getRunbooks],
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
    expect(result.data).toHaveLength(0)
  })
})

describe('sample content', () => {
  const services = ['dns', 'media', 'media-share', 'storage', 'docs', 'home', 'firewall']

  it('names only demo inventory hosts and services', async () => {
    for (const tile of (await getStatusTiles('demo')).data) expect(services).toContain(tile.serviceId)
  })

  it('has runbooks and a chat example', async () => {
    expect((await getRunbooks('demo')).data.length).toBeGreaterThan(0)
    expect((await getChatExample('demo')).data.length).toBeGreaterThan(1)
  })
})

function Probe() {
  const { result, error } = useFeatureData(getRunbooks)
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
