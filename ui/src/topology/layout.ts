import type { Topology, TopologyEdge, TopologyNode } from '../api/types'

/** Fixed size of one node box, and the gaps between boxes and columns. */
export const NODE_WIDTH = 160
export const NODE_HEIGHT = 44
export const COLUMN_GAP = 80
export const ROW_GAP = 24
export const PADDING = 24

/** One node with its top-left corner in the layout's coordinate system. */
export interface LaidOutNode extends TopologyNode {
  x: number
  y: number
}

/** The svg geometry: nodes in three columns, plus the viewBox size. */
export interface TopologyLayout {
  nodes: LaidOutNode[]
  edges: TopologyEdge[]
  width: number
  height: number
}

/** Columns left to right: VLANs, hosts, services. */
const COLUMN_KINDS = ['vlan', 'host', 'service'] as const

function compareNodes(left: TopologyNode, right: TopologyNode): number {
  const byLabel = left.label.localeCompare(right.label)
  return byLabel !== 0 ? byLabel : left.id.localeCompare(right.id)
}

/**
 * Lay a topology out in three fixed columns (VLANs, hosts, services), each
 * sorted by label and spaced evenly. Edges whose source or target is not a
 * laid-out node are dropped, so the view never draws a line to nothing. The
 * viewBox is as wide as the three columns and as tall as the tallest one.
 */
export function layoutTopology(topology: Topology): TopologyLayout {
  const nodes: LaidOutNode[] = []
  let tallest = 0

  COLUMN_KINDS.forEach((kind, column) => {
    const columnNodes = topology.nodes.filter((node) => node.kind === kind).sort(compareNodes)
    tallest = Math.max(tallest, columnNodes.length)
    columnNodes.forEach((node, row) => {
      nodes.push({
        ...node,
        x: PADDING + column * (NODE_WIDTH + COLUMN_GAP),
        y: PADDING + row * (NODE_HEIGHT + ROW_GAP),
      })
    })
  })

  const laidOutIds = new Set(nodes.map((node) => node.id))
  const edges = topology.edges.filter(
    (edge) => laidOutIds.has(edge.source) && laidOutIds.has(edge.target),
  )

  return {
    nodes,
    edges,
    width:
      PADDING * 2 +
      COLUMN_KINDS.length * NODE_WIDTH +
      (COLUMN_KINDS.length - 1) * COLUMN_GAP,
    height:
      PADDING * 2 +
      (tallest === 0 ? 0 : tallest * NODE_HEIGHT + (tallest - 1) * ROW_GAP),
  }
}
