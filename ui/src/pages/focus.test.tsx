import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { App } from '../app/App'
import services from '../test/fixtures/services.json'
import topology from '../test/fixtures/topology.json'
import { goTo, liveHub } from '../test/hub'
import { answer } from '../test/session'

/** A hub that keeps what it saved: its list has the change as soon as the save is answered. */
function caseHub(save: (answerIt: () => Response) => Response | Promise<Response>) {
  let item = CASE
  liveHub({
    '/api/cases?limit=200': () => answer([item]),
    '/api/cases/3': () =>
      save(() => {
        item = { ...CASE, status: 'resolved' }
        return answer(item)
      }),
  })
}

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
    caseHub((answerIt) => answerIt())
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

  it('leaves the focus alone when a case is saved late', async () => {
    const user = userEvent.setup()
    let finish: () => void = () => undefined
    caseHub((answerIt) => new Promise((resolve) => (finish = () => resolve(answerIt()))))
    goTo('#/cases')
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /Docs are gone/ }))
    await user.click(screen.getByRole('button', { name: 'Resolve' }))
    const search = screen.getByLabelText('Search')
    await user.click(search)
    await act(async () => finish())
    await screen.findByRole('button', { name: 'Reopen' })
    expect(document.activeElement).toBe(search)
  })

  it('does not move to a pin button that appears much later', async () => {
    window.localStorage.setItem('aurafarm.pins', JSON.stringify(['docs']))
    const user = userEvent.setup()
    let finish: (response: Response) => void = () => undefined
    liveHub({ '/api/topology': () => new Promise<Response>((resolve) => (finish = resolve)) })
    render(<App />)
    await screen.findByRole('button', { name: 'Unpin Docs' })
    await user.click(screen.getByRole('button', { name: 'VLAN' }))
    await user.click(screen.getByRole('button', { name: 'Unpin Docs' }))
    const category = screen.getByRole('button', { name: 'VLAN' })
    category.focus()
    await act(async () => finish(answer(topology)))
    await screen.findAllByRole('button', { name: 'Pin Docs' })
    expect(document.activeElement).toBe(category)
  })

  it.each([
    ['#/services', '/api/services', 'services'],
    ['#/topology', '/api/topology', 'topology'],
    ['#/discovery', '/api/discovery', 'discovery'],
  ])('%s keeps it on the page when Retry fails again', async (hash, path, what) => {
    const user = userEvent.setup()
    liveHub({ [path]: () => answer({ detail: 'broken' }, 500) })
    goTo(hash)
    render(<App />)
    await user.click(await screen.findByRole('button', { name: `Retry: ${what}` }))
    await screen.findByRole('button', { name: `Retry: ${what}` })
    expect(document.activeElement).toBe(screen.getByRole('main'))
  })
})
