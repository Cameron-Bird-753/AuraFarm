import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import { goTo, liveHub } from '../test/hub'
import { answer } from '../test/session'

const CASE = {
  id: 3, title: 'Docs are gone', service: 'docs', status: 'open', symptoms: '', root_cause: '', resolution: '',
  opened_at: '2026-12-25T10:00:00Z', resolved_at: null, checks: [],
}

beforeEach(() => {
  window.localStorage.clear()
  goTo('#/')
})
afterEach(() => vi.unstubAllGlobals())

describe('The focus goes where the new content is', () => {
  it('moves to the service details, which can be far from the card', async () => {
    const user = userEvent.setup()
    liveHub({
      '/api/services/dns': { ...services[0], id: 'dns', name: 'DNS', dependencies: [] },
      '/api/services/dns/history?limit=20': { service: 'dns', instance: null, events: [] },
    })
    goTo('#/services')
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'DNS' }))
    expect(document.activeElement).toBe(screen.getByRole('complementary', { name: 'Service details' }))
    await screen.findByText('No dependencies recorded')
    expect(document.activeElement).toBe(screen.getByRole('complementary', { name: 'Service details' }))
    await user.keyboard('{Escape}')
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'DNS' }))
  })

  it('moves to the case that was opened, edited and saved', async () => {
    const user = userEvent.setup()
    liveHub({
      '/api/cases?limit=200': [CASE],
      '/api/cases/3': () => answer({ ...CASE, status: 'resolved' }),
    })
    goTo('#/cases')
    render(<App />)
    const detail = () => screen.getByRole('region', { name: 'Case detail' })
    const first = await screen.findByRole('button', { name: /Docs are gone/ })
    expect(document.activeElement).toBe(document.body)
    await user.click(first)
    expect(document.activeElement).toBe(detail())
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    expect(document.activeElement).toBe(detail())
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    await user.click(screen.getByRole('button', { name: 'Resolve' }))
    await screen.findByRole('button', { name: 'Reopen' })
    expect(document.activeElement).toBe(detail())
  })

  it('stays on the pin button when its card moves to another group', async () => {
    const user = userEvent.setup()
    liveHub()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Pin Docs' }))
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Unpin Docs' }))
    await user.keyboard('{Enter}')
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Pin Docs' }))
  })

  it('stays on Run again when discovery has run again', async () => {
    const user = userEvent.setup()
    liveHub()
    goTo('#/discovery')
    render(<App />)
    const button = await screen.findByRole('button', { name: 'Run again' })
    expect(document.activeElement).toBe(document.body)
    await user.click(button)
    await vi.waitFor(() =>
      expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Run again' })),
    )
  })
})
