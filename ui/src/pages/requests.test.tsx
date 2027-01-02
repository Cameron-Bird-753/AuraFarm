import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { LIMIT_MS, PAGE_MS } from '../api/refresh'
import { App } from '../app/App'
import { goTo, liveHub, never } from '../test/hub'
import { answer } from '../test/session'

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
  const published = { services: [{ name: 'Name lookups', status: 'up' }] }

  function show(reply: () => Response | Promise<Response>) {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const calls = vi.fn(reply)
    liveHub({ '/api/status': calls })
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
    const calls = show(() => (hangs ? never() : answer(published)))
    await screen.findByText('Name lookups')
    hangs = true
    await act(() => vi.advanceTimersByTimeAsync(PAGE_MS + LIMIT_MS + 1_000))
    expect(screen.getByText('Status is unavailable right now')).toBeDefined()
    expect(calls).toHaveBeenCalledTimes(2)
    hangs = false
    await act(() => vi.advanceTimersByTimeAsync(PAGE_MS))
    expect(await screen.findByText('Name lookups')).toBeDefined()
  })

  it('asks nothing in a hidden tab, and at once when it is shown again', async () => {
    const calls = show(() => answer(published))
    await screen.findByText('Name lookups')
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    await act(() => vi.advanceTimersByTimeAsync(3 * PAGE_MS))
    expect(calls).toHaveBeenCalledTimes(1)
    hidden.mockReturnValue(false)
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(calls).toHaveBeenCalledTimes(2)
  })
})
