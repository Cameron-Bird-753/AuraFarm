import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import { goTo, liveHub, never } from '../test/hub'
import { answer } from '../test/session'
import { REFRESH_MS } from '../status/StatusPage'

beforeEach(() => goTo('#/'))
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('Requests of a page that was left', () => {
  it.each([
    ['#/', '/api/resources'],
    ['#/settings', '/api/instances'],
    ['#/cases', '/api/cases?limit=200'],
  ])('%s gives up %s', async (hash, path) => {
    const stub = liveHub({ [path]: never })
    goTo(hash)
    const { unmount } = render(<App />)
    const signal = () => stub.mock.calls.find((call) => call[0] === path)?.[1]?.signal
    await vi.waitFor(() => expect(signal()?.aborted).toBe(false))
    unmount()
    expect(signal()?.aborted).toBe(true)
  })
})

describe('The status page on a wall', () => {
  const demo = { status: 'ok', version: '0.1.0', mode: 'demo', contract: 1 }

  function show(reply: () => Response | Promise<Response>) {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const calls = vi.fn(reply)
    liveHub({ '/api/health': demo, '/api/services': calls })
    goTo('#/status')
    render(<App />)
    return calls
  }

  it('does not ask again while the hub is still answering', async () => {
    const calls = show(never)
    await vi.waitFor(() => expect(calls).toHaveBeenCalledTimes(1))
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(20_000)
    })
    expect(calls).toHaveBeenCalledTimes(1)
  })

  it('gives up a request that never ends, says so, and goes on asking', async () => {
    let hangs = false
    const calls = show(() => (hangs ? never() : answer(services)))
    await screen.findByText('Name lookups')
    hangs = true
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_MS + 31_000))
    expect(screen.getByText('Status is unavailable right now')).toBeDefined()
    expect(calls).toHaveBeenCalledTimes(2)
    hangs = false
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_MS))
    expect(await screen.findByText('Name lookups')).toBeDefined()
  })

  it('asks nothing in a hidden tab, and at once when it is shown again', async () => {
    const calls = show(() => answer(services))
    await screen.findByText('Name lookups')
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    await act(() => vi.advanceTimersByTimeAsync(3 * REFRESH_MS))
    expect(calls).toHaveBeenCalledTimes(1)
    hidden.mockReturnValue(false)
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(calls).toHaveBeenCalledTimes(2)
  })
})
