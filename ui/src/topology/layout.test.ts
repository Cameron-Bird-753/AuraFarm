import { describe, expect, it } from 'vitest'

import type { Topology, TopologyNode } from '../api/types'
import {
  COLUMN_GAP,
  NODE_HEIGHT,
  NODE_WIDTH,
  PADDING,
  ROW_GAP,
  layoutTopology,
  type LaidOutNode,
} from './layout'

const NODES: TopologyNode[] = [
  { id: 'vlan:users', kind: 'vlan', label: 'Users', status: 'unknown' },
  { id: 'vlan:services', kind: 'vlan', label: 'Services', status: 'unknown' },
  { id: 'host:pve2', kind: 'host', label: 'pve2', status: 'up' },
  { id: 'host:pve1', kind: 'host', label: 'pve1', status: 'up' },
  { id: 'host:truenas', kind: 'host', label: 'truenas', status: 'degraded' },
  { id: 'service:media', kind: 'service', label: 'Media server', status: 'down' },
  { id: 'service:dns', kind: 'service', label: 'DNS', status: 'up' },
  { id: 'service:docs', kind: 'service', label: 'Docs', status: 'up' },
  { id: 'service:home', kind: 'service', label: 'Home automation', status: 'unknown' },
]

const TOPOLOGY: Topology = {
  nodes: NODES,
  edges: [
    { source: 'host:pve1', target: 'vlan:users', kind: 'in_vlan' },
    { source: 'service:dns', target: 'host:pve1', kind: 'runs_on' },
    { source: 'service:media', target: 'service:dns', kind: 'depends_on' },
    { source: 'service:ghost', target: 'service:dns', kind: 'depends_on' },
    { source: 'service:media', target: 'host:ghost', kind: 'runs_on' },
  ],
}

function column(layoutNodes: LaidOutNode[], kind: TopologyNode['kind']): LaidOutNode[] {
  return layoutNodes.filter((node) => node.kind === kind).sort((left, right) => left.y - right.y)
}

describe('layoutTopology', () => {
  it('places VLANs, hosts and services in three left-to-right columns', () => {
    const layout = layoutTopology(TOPOLOGY)

    expect(layout.nodes).toHaveLength(NODES.length)
    const columns = (['vlan', 'host', 'service'] as const).map((kind) =>
      new Set(column(layout.nodes, kind).map((node) => node.x)),
    )
    for (const xValues of columns) {
      expect(xValues.size).toBe(1)
    }
    const [vlanX, hostX, serviceX] = columns.map((xValues) => [...xValues][0])
    expect(vlanX).toBeLessThan(hostX)
    expect(hostX).toBeLessThan(serviceX)
    expect(serviceX - hostX).toBe(NODE_WIDTH + COLUMN_GAP)
  })

  it('orders nodes inside a column by label', () => {
    const layout = layoutTopology(TOPOLOGY)

    const hostLabels = column(layout.nodes, 'host').map((node) => node.label)
    expect(hostLabels).toEqual(['pve1', 'pve2', 'truenas'])

    const vlanLabels = column(layout.nodes, 'vlan').map((node) => node.label)
    expect(vlanLabels).toEqual(['Services', 'Users'])
  })

  it('spaces nodes inside a column without overlap', () => {
    const layout = layoutTopology(TOPOLOGY)

    for (const kind of ['vlan', 'host', 'service'] as const) {
      const nodes = column(layout.nodes, kind)
      for (let index = 1; index < nodes.length; index += 1) {
        expect(nodes[index].y - nodes[index - 1].y).toBe(NODE_HEIGHT + ROW_GAP)
      }
    }
  })

  it('drops edges that reference a node outside the layout', () => {
    const layout = layoutTopology(TOPOLOGY)

    expect(layout.edges).toEqual([
      { source: 'host:pve1', target: 'vlan:users', kind: 'in_vlan' },
      { source: 'service:dns', target: 'host:pve1', kind: 'runs_on' },
      { source: 'service:media', target: 'service:dns', kind: 'depends_on' },
    ])
  })

  it('sizes the viewBox from the three columns and the tallest one', () => {
    const layout = layoutTopology(TOPOLOGY)

    expect(layout.width).toBe(PADDING * 2 + 3 * NODE_WIDTH + 2 * COLUMN_GAP)
    expect(layout.height).toBe(PADDING * 2 + 4 * NODE_HEIGHT + 3 * ROW_GAP)
  })

  it('keeps a viewBox for an empty topology', () => {
    const layout = layoutTopology({ nodes: [], edges: [] })

    expect(layout).toEqual({
      nodes: [],
      edges: [],
      width: PADDING * 2 + 3 * NODE_WIDTH + 2 * COLUMN_GAP,
      height: PADDING * 2,
    })
  })
})
