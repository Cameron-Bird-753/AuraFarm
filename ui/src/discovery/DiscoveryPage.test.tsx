import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Discovery } from '../api/types'
import discoveryFixtureText from '../test/fixtures/discovery.json?raw'
import { DiscoveryPage } from './DiscoveryPage'

const DISCOVERY = JSON.parse(discoveryFixtureText) as Discovery

const NEW_TITLE = 'Found by adapters, not in the inventory'
const MISSING_TITLE = 'In the inventory, not found'
const ERRORS_TITLE = 'Adapters that could not be read'
const PROPOSALS_TEXT = 'Proposals only: the inventory YAML is never changed by the hub.'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 404 ? 'Not Found' : '',
    json: async () => body,
  } as unknown as Response
}

/** The `<section>` under the heading with `title`. */
function sectionByTitle(title: string): HTMLElement {
  const heading = screen.getByRole('heading', { name: title })
  const section = heading.closest('section')
  if (section === null) {
    throw new Error(`no section for ${title}`)
  }
  return section
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('DiscoveryPage', () => {
  it('shows the checked time, the matched count, the proposal sentence and every row', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(DISCOVERY))
    vi.stubGlobal('fetch', fetchMock)
    const { container } = render(<DiscoveryPage />)

    expect(screen.getByText('Loading discovery…')).toBeDefined()
    expect(await screen.findByRole('heading', { name: NEW_TITLE })).toBeDefined()

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/discovery',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )

    const checked = container.querySelector('time')
    expect(checked?.getAttribute('datetime')).toBe(DISCOVERY.checked_at)
    expect(checked?.textContent).not.toBe('')

    expect(screen.getByText(`Matched: ${DISCOVERY.matched}`)).toBeDefined()
    expect(screen.getByText(PROPOSALS_TEXT)).toBeDefined()

    const newSection = sectionByTitle(NEW_TITLE)
    for (const entity of DISCOVERY.new) {
      const row = within(newSection).getByText(`id: ${entity.id}`).closest('li')
      if (row === null) {
        throw new Error(`no row for ${entity.id}`)
      }
      expect(within(row).getByText(entity.name)).toBeDefined()
      expect(within(row).getByText(`instance: ${entity.instance}`)).toBeDefined()
    }

    const missingSection = sectionByTitle(MISSING_TITLE)
    for (const entry of DISCOVERY.missing) {
      expect(within(missingSection).getByText(entry.item)).toBeDefined()
      expect(within(missingSection).getByText(`entity: ${entry.entity}`)).toBeDefined()
    }

    const errorsSection = sectionByTitle(ERRORS_TITLE)
    for (const entry of DISCOVERY.errors) {
      expect(within(errorsSection).getByText(entry.instance)).toBeDefined()
      expect(within(errorsSection).getByText(new RegExp(`^reason: ${entry.reason}`))).toBeDefined()
    }
  })

  it('groups new entities by kind, with one heading per kind', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(DISCOVERY)))

    render(<DiscoveryPage />)

    await screen.findByRole('heading', { name: NEW_TITLE })
    const newSection = sectionByTitle(NEW_TITLE)
    const kindTitles = within(newSection)
      .getAllByRole('heading', { level: 4 })
      .map((heading) => heading.textContent)
    expect(kindTitles).toEqual(['dataset', 'storage'])

    const groups = newSection.querySelectorAll('.discovery-group')
    expect(groups).toHaveLength(2)
    expect(within(groups[0] as HTMLElement).getAllByRole('listitem')).toHaveLength(1)
    expect(within(groups[1] as HTMLElement).getAllByRole('listitem')).toHaveLength(2)
  })

  it('shows None in every empty section', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse({
          new: [],
          missing: [],
          matched: 0,
          errors: [],
          checked_at: '2026-12-06T00:00:00+00:00',
        } satisfies Discovery),
      ),
    )

    render(<DiscoveryPage />)

    await screen.findByRole('heading', { name: NEW_TITLE })
    expect(screen.getAllByText('None')).toHaveLength(3)
  })

  it('shows an entity name containing markup as plain text', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse({
          ...DISCOVERY,
          new: [
            {
              id: 'demo:pve1:vm/200',
              kind: 'vm',
              name: 'Media <b>server</b>',
              instance: 'demo:pve1',
            },
          ],
        } satisfies Discovery),
      ),
    )
    const { container } = render(<DiscoveryPage />)

    await screen.findByRole('heading', { name: NEW_TITLE })

    expect(screen.getByText('Media <b>server</b>')).toBeDefined()
    expect(container.querySelector('b')).toBeNull()
  })

  it('shows the error and Retry loads again', async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(jsonResponse(DISCOVERY))
    vi.stubGlobal('fetch', fetchMock)

    render(<DiscoveryPage />)

    expect(await screen.findByText('Could not load discovery: the hub cannot be reached; check that it is running')).toBeDefined()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Retry: discovery' }))

    expect(await screen.findByRole('heading', { name: NEW_TITLE })).toBeDefined()
    expect(screen.getByText(`Matched: ${DISCOVERY.matched}`)).toBeDefined()
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('Run again fetches again and replaces the result', async () => {
    const secondRun: Discovery = {
      ...DISCOVERY,
      matched: 9,
      new: [],
      checked_at: '2026-12-07T10:00:00+00:00',
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(DISCOVERY))
      .mockResolvedValueOnce(jsonResponse(secondRun))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    const { container } = render(<DiscoveryPage />)

    expect(await screen.findByText(`Matched: ${DISCOVERY.matched}`)).toBeDefined()
    expect(container.querySelector('time')?.getAttribute('datetime')).toBe(DISCOVERY.checked_at)

    await user.click(screen.getByRole('button', { name: 'Run again' }))

    expect(await screen.findByText('Matched: 9')).toBeDefined()
    expect(screen.queryByText(`Matched: ${DISCOVERY.matched}`)).toBeNull()
    expect(container.querySelector('time')?.getAttribute('datetime')).toBe(secondRun.checked_at)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('aborts the request on unmount', () => {
    let signal: AbortSignal | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn((_path: string, init?: RequestInit) => {
        signal = init?.signal ?? undefined
        return new Promise<Response>(() => {})
      }),
    )

    const { unmount } = render(<DiscoveryPage />)

    expect(signal?.aborted).toBe(false)
    unmount()
    expect(signal?.aborted).toBe(true)
  })
})
