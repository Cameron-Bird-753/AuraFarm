import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getJson } from './client'
import { startRefresh, type Refresher, type RefreshOptions } from './refresh'

const EVERY = 30_000
const started: Refresher[] = []

/** A source whose answers the test gives, and what came out of it. */
function start(options: Partial<RefreshOptions<string>> = {}) {
  const asked: { signal: AbortSignal; answer: (text: string) => void; fail: () => void }[] = []
  const out: string[] = []
  const refresh = startRefresh<string>({
    load: (signal) =>
      new Promise((resolve, reject) => {
        asked.push({ signal, answer: resolve, fail: () => reject(new Error('down')) })
      }),
    every: EVERY,
    retry: EVERY,
    slowest: 300_000,
    limit: 10_000,
    onData: (data) => out.push(data),
    onError: (error) => out.push(`error: ${error.message}`),
    onOld: () => out.push('old'),
    ...options,
  })
  started.push(refresh)
  return { refresh, asked, out }
}

const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms)
const hide = (hidden: boolean) => {
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(hidden)
  document.dispatchEvent(new Event('visibilitychange'))
}

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  started.splice(0).forEach((refresh) => refresh.stop())
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('startRefresh', () => {
  it('waits for an answer before it counts to the next question', async () => {
    const { asked, out } = start()
    await wait(9_000)
    expect(asked).toHaveLength(1)
    asked[0].answer('one')
    await wait(EVERY - 1)
    expect(asked).toHaveLength(1)
    await wait(1)
    expect(asked).toHaveLength(2)
    expect(out).toEqual(['one'])
  })

  it('gives up an answer that takes too long, and ignores it when it comes after all', async () => {
    const { asked, out } = start()
    await wait(10_000)
    expect(asked[0].signal.aborted).toBe(true)
    asked[0].answer('late')
    await wait(0)
    expect(out).toEqual(['error: the hub did not answer in 10 s'])
  })

  it('drops the answer that is on its way when told to ask now', async () => {
    const { refresh, asked, out } = start()
    refresh.now()
    asked[1].answer('after the change')
    asked[0].answer('before the change')
    await wait(0)
    expect(asked[0].signal.aborted).toBe(true)
    expect(out).toEqual(['after the change'])
  })

  it('asks less and less often while it fails, and at the old pace after an answer', async () => {
    const { asked } = start()
    for (const pause of [30_000, 60_000, 120_000, 240_000, 300_000, 300_000]) {
      const before = asked.length
      asked[before - 1].fail()
      await wait(pause - 1)
      expect(asked).toHaveLength(before)
      await wait(1)
      expect(asked).toHaveLength(before + 1)
    }
    const before = asked.length
    asked[before - 1].answer('back')
    await wait(EVERY)
    expect(asked).toHaveLength(before + 1)
  })

  it('asks nothing in a hidden tab, and catches up when it is shown', async () => {
    const { asked, out } = start()
    asked[0].answer('one')
    await wait(0)
    hide(true)
    await wait(10 * EVERY)
    expect(asked).toHaveLength(1)
    hide(false)
    expect(asked).toHaveLength(2)
    // What is on screen is from long ago: that is said before the answer is there.
    expect(out).toEqual(['one', 'old'])
  })

  it('does not ask because a tab is shown again when it is not time yet', async () => {
    const { asked } = start()
    asked[0].answer('one')
    await wait(1_000)
    hide(true)
    hide(false)
    window.dispatchEvent(new Event('focus'))
    expect(asked).toHaveLength(1)
    await wait(EVERY - 1_000)
    expect(asked).toHaveLength(2)
  })

  it('goes on when the clock is set back', async () => {
    const { asked } = start()
    asked[0].answer('one')
    await wait(0)
    hide(true)
    vi.setSystemTime(Date.now() - 86_400_000)
    hide(false)
    expect(asked).toHaveLength(2)
  })

  it('asks nothing while held, and at once when let go', async () => {
    const { refresh, asked } = start()
    asked[0].fail()
    await wait(0)
    refresh.hold(true)
    await wait(10 * EVERY)
    window.dispatchEvent(new Event('focus'))
    expect(asked).toHaveLength(1)
    refresh.hold(false)
    expect(asked).toHaveLength(2)
  })

  it('keeps the pause of a hidden tab when it is let go there', async () => {
    const { refresh, asked } = start()
    asked[0].answer('one')
    await wait(0)
    hide(true)
    refresh.hold(true)
    refresh.hold(false)
    expect(asked).toHaveLength(1)
    hide(false)
    expect(asked).toHaveLength(2)
  })

  it('asks once without a pace, and again after a hold only when it had failed', async () => {
    const good = start({ every: null })
    const bad = start({ every: null })
    good.asked[0].answer('one')
    bad.asked[0].fail()
    await wait(10 * EVERY)
    for (const { refresh } of [good, bad]) {
      refresh.hold(true)
      refresh.hold(false)
    }
    expect(good.asked).toHaveLength(1)
    expect(bad.asked).toHaveLength(2)
  })

  it('says and asks nothing after stop', async () => {
    const { refresh, asked, out } = start()
    refresh.stop()
    expect(asked[0].signal.aborted).toBe(true)
    asked[0].answer('late')
    window.dispatchEvent(new Event('focus'))
    await wait(10 * EVERY)
    expect(asked).toHaveLength(1)
    expect(out).toEqual([])
  })
})

describe('What the page asks by itself', () => {
  const headers: unknown[] = []
  const isAutomatic = () =>
    headers.map((sent) => 'X-AuraFarm-Automatic' in (sent as Record<string, string>))

  it('is marked for the hub; what the user asked for is not', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_input: unknown, init?: RequestInit) => {
        headers.push(init?.headers)
        return new Response('"one"')
      }),
    )
    const { refresh } = start({ load: (signal) => getJson<string>('/api/services', signal) })
    await wait(EVERY)
    refresh.now()
    await wait(0)
    refresh.soon()
    await wait(0)
    vi.unstubAllGlobals()
    expect(isAutomatic()).toEqual([false, true, false, true])
  })
})
