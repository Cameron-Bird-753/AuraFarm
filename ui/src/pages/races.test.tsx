import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import { PINS_KEY } from '../dashboard/pins'
import { goTo, liveHub, never } from '../test/hub'
import { answer } from '../test/session'

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }))

beforeEach(() => {
  window.localStorage.clear()
  vi.useFakeTimers()
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('The session question at the start', () => {
  it('is given up when the hub hangs, and asked again', async () => {
    let hangs = true
    const inner = liveHub()
    vi.stubGlobal('fetch', (input: unknown, init?: RequestInit) => (hangs ? never() : inner(input, init)))
    goTo('#/cases')
    render(<App />)
    await wait(0)
    expect(screen.getByText('Checking sign-in...')).toBeDefined()
    await wait(10_000)
    expect(screen.getAllByText('Hub unreachable').length).toBeGreaterThan(0)
    hangs = false
    await wait(5_000)
    expect(screen.getByText('robin')).toBeDefined()
    expect(screen.getByText('No cases yet.')).toBeDefined()
  })
})

describe('Pins in two tabs', () => {
  it('keeps a pin that the other tab made', async () => {
    liveHub()
    goTo('#/')
    render(<App />)
    await wait(0)
    window.localStorage.setItem(PINS_KEY, '["media"]')
    fireEvent(window, new StorageEvent('storage', { key: PINS_KEY }))
    expect(screen.getByRole('button', { name: 'Unpin Media server' })).toBeDefined()
    click('Pin DNS')
    expect(JSON.parse(window.localStorage.getItem(PINS_KEY) ?? '')).toEqual(['media', 'dns'])
  })
})

describe('The Console', () => {
  function open() {
    const saved: { checks: string[] }[] = []
    let checks = 0
    let hold: Promise<void> | null = null
    liveHub({
      '/api/checks': async (init?: RequestInit) => {
        checks += 1
        const detail = `check ${checks}`
        await hold
        return answer({ port: null, ...JSON.parse(String(init?.body)), outcome: 'pass', detail, duration_ms: 1 })
      },
      '/api/cases': (init?: RequestInit) => {
        saved.push(JSON.parse(String(init?.body)) as { checks: string[] })
        return answer({ id: saved.length }, 201)
      },
    })
    goTo('#/console')
    render(<App />)
    return { saved, count: () => checks, hang: (until: Promise<void> | null) => (hold = until) }
  }

  it('runs a check once for a double click', async () => {
    const hub = open()
    await wait(0)
    let finish: () => void = () => undefined
    hub.hang(new Promise((resolve) => (finish = resolve)))
    click('DNS lookup')
    click('DNS lookup')
    expect(hub.count()).toBe(1)
    finish()
    await wait(0)
    hub.hang(null)
    click('DNS lookup')
    expect(hub.count()).toBe(2)
  })

  it('does not call checks saved that did not fit in the case', async () => {
    const hub = open()
    await wait(0)
    for (let index = 0; index < 53; index += 1) {
      click('DNS lookup')
      await wait(0)
    }
    const button = screen.getByRole('button', { name: 'Save as case' }) as HTMLButtonElement
    click('Save as case')
    await wait(0)
    expect(hub.saved[0].checks).toHaveLength(50)
    expect(button.disabled).toBe(false)
    click('Save as case')
    await wait(0)
    expect(hub.saved[1].checks.map((line) => line.replace(/.*(check \d+)$/, '$1'))).toEqual(['check 1', 'check 2', 'check 3'])
    expect(button.disabled).toBe(true)
  })
})
