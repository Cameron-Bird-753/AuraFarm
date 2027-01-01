import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Topology } from '../api/types'
import topologyFixtureText from '../test/fixtures/topology.json?raw'
import { TopologyPage } from './TopologyPage'
import { layoutTopology } from './layout'

const TOPOLOGY = JSON.parse(topologyFixtureText) as Topology

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 404 ? 'Not Found' : '',
    json: async () => body,
  } as unknown as Response
}

beforeEach(() => {
  window.history.replaceState(null, '', '/')
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('TopologyPage', () => {
  it('shows the loading text and then the nodes with their aria-labels', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(TOPOLOGY))
    vi.stubGlobal('fetch', fetchMock)

    render(<TopologyPage />)

    expect(screen.getByText('Loading topology…')).toBeDefined()
    expect(await screen.findByLabelText('DNS, service, up')).toBeDefined()
    expect(screen.getByLabelText('pve1, host, up')).toBeDefined()
    expect(screen.getByLabelText('Users, vlan, unknown')).toBeDefined()
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/topology',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
  })

  it('sizes the svg viewBox from the layout', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(TOPOLOGY)))
    const { container } = render(<TopologyPage />)

    await screen.findByLabelText('DNS, service, up')

    const layout = layoutTopology(TOPOLOGY)
    const svg = container.querySelector('svg')
    expect(svg?.getAttribute('viewBox')).toBe(`0 0 ${layout.width} ${layout.height}`)
  })

  it('shows each status as text and as the health data attribute', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(TOPOLOGY)))

    render(<TopologyPage />)

    const upNode = await screen.findByLabelText('DNS, service, up')
    expect(upNode.getAttribute('data-health')).toBe('up')
    expect(within(upNode).getByText('up')).toBeDefined()
    expect(upNode.querySelector('rect')).not.toBeNull()

    const downNode = screen.getByLabelText('Home automation, service, down')
    expect(downNode.getAttribute('data-health')).toBe('down')
    expect(within(downNode).getByText('down')).toBeDefined()
  })

  it('draws depends_on edges dashed and other edges solid', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(TOPOLOGY)))
    const { container } = render(<TopologyPage />)

    await screen.findByLabelText('DNS, service, up')

    const dependsOn = container.querySelectorAll('line.topology-edge-depends_on')
    expect(dependsOn.length).toBe(5)
    for (const line of dependsOn) {
      expect(line.getAttribute('stroke-dasharray')).toBe('6 4')
    }
    const runsOn = container.querySelector('line[data-kind="runs_on"]')
    expect(runsOn?.getAttribute('stroke-dasharray')).toBeNull()
  })

  it('lists the degraded and down nodes under Nodes needing attention', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(TOPOLOGY)))

    render(<TopologyPage />)

    await screen.findByLabelText('DNS, service, up')
    expect(screen.getByRole('heading', { name: 'Nodes needing attention' })).toBeDefined()
    const items = within(screen.getByRole('list'))
      .getAllByRole('listitem')
      .map((item) => item.textContent)
    expect(items).toHaveLength(4)
    expect(items).toEqual(
      expect.arrayContaining([
        'Home automation (service) — down',
        'homeassistant (host) — down',
        'Media share (service) — degraded',
        'truenas (host) — degraded',
      ]),
    )
  })

  it('shows None when no node needs attention', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse({
          nodes: [{ id: 'service:dns', kind: 'service', label: 'DNS', status: 'up' }],
          edges: [],
        }),
      ),
    )

    render(<TopologyPage />)

    expect(await screen.findByText('None')).toBeDefined()
  })

  it('opens the service detail hash on click of a service node', async () => {
    const user = userEvent.setup()
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(TOPOLOGY)))

    render(<TopologyPage />)

    await user.click(await screen.findByRole('button', { name: 'DNS, service, up' }))

    expect(window.location.hash).toBe('#/service/dns')
  })

  it('opens the service detail hash on Enter of a service node', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(TOPOLOGY)))

    render(<TopologyPage />)

    const node = await screen.findByRole('button', { name: 'Media share, service, degraded' })
    fireEvent.keyDown(node, { key: 'Enter' })

    expect(window.location.hash).toBe('#/service/media-share')
  })

  it('does not make a host node a button or a link', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(TOPOLOGY)))

    render(<TopologyPage />)

    const host = await screen.findByLabelText('pve1, host, up')
    expect(host.getAttribute('role')).toBeNull()
    expect(screen.queryByRole('button', { name: 'pve1, host, up' })).toBeNull()

    const vlan = screen.getByLabelText('Users, vlan, unknown')
    expect(vlan.getAttribute('role')).toBeNull()

    fireEvent.click(host)
    fireEvent.keyDown(host, { key: 'Enter' })

    expect(window.location.hash).toBe('')
  })

  it('shows the error and Retry loads again', async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(jsonResponse(TOPOLOGY))
    vi.stubGlobal('fetch', fetchMock)

    render(<TopologyPage />)

    expect(await screen.findByText('Could not load topology: the hub cannot be reached; check that it is running')).toBeDefined()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Retry: topology' }))

    expect(await screen.findByLabelText('DNS, service, up')).toBeDefined()
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('shows the empty state', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ nodes: [], edges: [] })))

    render(<TopologyPage />)

    expect(await screen.findByText('No topology in the inventory')).toBeDefined()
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

    const { unmount } = render(<TopologyPage />)

    expect(signal?.aborted).toBe(false)
    unmount()
    expect(signal?.aborted).toBe(true)
  })
})
