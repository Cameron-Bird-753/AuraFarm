import { render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { answer } from '../test/session'
import { layoutTopology, NODE_WIDTH } from './layout'
import { TopologyPage } from './TopologyPage'

const LONG = 'living-room-media-center.home.arpa'
const TOPOLOGY = {
  nodes: [{ id: 'service:a', kind: 'service' as const, label: LONG, status: 'up' as const }],
  edges: [],
}

afterEach(() => vi.unstubAllGlobals())

it('keeps a long name inside its box and stays readable on a phone', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => answer(TOPOLOGY)))
  render(<TopologyPage />)
  const node = await screen.findByRole('button', { name: `${LONG}, service, up` })
  const label = node.querySelector('.topology-node-label') as SVGTextElement
  expect(label.textContent).toMatch(/^living-room-media.*…$/)
  // The inner svg cuts off what is wider than the box.
  expect(Number(label.closest('svg')?.getAttribute('width'))).toBeLessThan(NODE_WIDTH)
  expect(within(node).getByText(`${LONG}, service, up`)).toBeDefined()
  // The map scrolls sideways instead of shrinking the text.
  const map = screen.getByRole('group', { name: 'Topology map' })
  expect(map.style.minWidth).toBe(`${layoutTopology(TOPOLOGY).width}px`)
})
