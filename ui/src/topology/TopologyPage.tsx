import type { KeyboardEvent } from 'react'

import { PAGE_MS } from '../api/refresh'
import type { Topology } from '../api/types'
import { useApi } from '../api/useApi'
import { LabSetup } from '../app/LabSetup'
import { LoadError } from '../app/LoadError'
import { OldData } from '../app/OldData'
import {
  NODE_HEIGHT,
  NODE_WIDTH,
  layoutTopology,
  type TopologyLayout,
} from './layout'
import './topology.css'

/** About as many characters as a box is wide; the full name is in the title and on the service. */
const LABEL_CHARS = 20

function shortLabel(label: string): string {
  const characters = [...label]
  return characters.length <= LABEL_CHARS
    ? label
    : `${characters.slice(0, LABEL_CHARS - 1).join('')}…`
}

/** The service id behind a `service:<id>` node id. */
function serviceId(nodeId: string): string {
  return nodeId.startsWith('service:') ? nodeId.slice('service:'.length) : nodeId
}

/** Send the browser to the Services detail panel for `nodeId`. */
function openService(nodeId: string) {
  window.location.hash = `#/service/${encodeURIComponent(serviceId(nodeId))}`
}

function isServiceNode(nodeId: string): boolean {
  return nodeId.startsWith('service:')
}

function handleNodeKeyDown(event: KeyboardEvent<SVGGElement>, nodeId: string) {
  if (isServiceNode(nodeId) && (event.key === 'Enter' || event.key === ' ')) {
    event.preventDefault()
    openService(nodeId)
  }
}

/** Nodes whose health needs a person, in label order. */
function attentionNodes(layout: TopologyLayout) {
  return layout.nodes
    .filter((node) => node.status === 'degraded' || node.status === 'down')
    .sort((left, right) => left.label.localeCompare(right.label))
}

/**
 * The topology screen: load `GET /api/topology`, keep it up to date,
 * and draw the inventory as a plain inline svg. Health is shown as
 * the node's fill colour and as text, and nodes needing attention are also
 * listed under the picture. Service nodes are buttons; host and VLAN nodes
 * are only focusable.
 */
export function TopologyPage() {
  const load = useApi<Topology>('/api/topology', PAGE_MS)

  if (load.state === 'loading') {
    return <p className="topology-state">Loading topology…</p>
  }

  if (load.state === 'error') {
    return (
      <LoadError
        what="topology"
        message={load.message}
        onRetry={load.retry}
      />
    )
  }

  if (load.data.nodes.length === 0) {
    return (
      <>
        <p className="topology-state">No topology in the inventory</p>
        <LabSetup empty />
      </>
    )
  }

  const layout = layoutTopology(load.data)
  const nodesById = new Map(layout.nodes.map((node) => [node.id, node]))
  const attention = attentionNodes(layout)

  return (
    <div className="topology-page">
      <OldData of={[load.old]} />
      <div className="topology-map">
        <svg
          className="topology-svg"
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          style={{ minWidth: layout.width }}
          role="group"
          aria-label="Topology map"
        >
          <g className="topology-edges" aria-hidden="true">
            {layout.edges.map((edge, index) => {
              const source = nodesById.get(edge.source)
              const target = nodesById.get(edge.target)
              if (source === undefined || target === undefined) {
                return null
              }
              return (
                <line
                  key={`${edge.source}->${edge.target}:${edge.kind}:${index}`}
                  className={`topology-edge topology-edge-${edge.kind}`}
                  data-kind={edge.kind}
                  strokeDasharray={edge.kind === 'depends_on' ? '6 4' : undefined}
                  x1={source.x + NODE_WIDTH / 2}
                  y1={source.y + NODE_HEIGHT / 2}
                  x2={target.x + NODE_WIDTH / 2}
                  y2={target.y + NODE_HEIGHT / 2}
                />
              )
            })}
          </g>
          <g className="topology-nodes">
            {layout.nodes.map((node) => (
              <g
                key={node.id}
                className={`topology-node topology-node-${node.kind}`}
                data-health={node.status}
                transform={`translate(${node.x}, ${node.y})`}
                tabIndex={0}
                role={isServiceNode(node.id) ? 'button' : undefined}
                aria-label={`${node.label}, ${node.kind}, ${node.status}`}
                onClick={isServiceNode(node.id) ? () => openService(node.id) : undefined}
                onKeyDown={(event) => handleNodeKeyDown(event, node.id)}
              >
                <title>{`${node.label}, ${node.kind}, ${node.status}`}</title>
                <rect width={NODE_WIDTH} height={NODE_HEIGHT} rx={6} />
                {/* An inner svg cuts off what is still too wide. */}
                <svg width={NODE_WIDTH - 4} height={NODE_HEIGHT}>
                  <text className="topology-node-label" x={12} y={18}>
                    {shortLabel(node.label)}
                  </text>
                  <text className="topology-node-status" x={12} y={34}>
                    {node.status}
                  </text>
                </svg>
              </g>
            ))}
          </g>
        </svg>
      </div>
      <section className="topology-attention" aria-labelledby="topology-attention-title">
        <h3 id="topology-attention-title">Nodes needing attention</h3>
        {attention.length === 0 ? (
          <p className="topology-attention-empty">None</p>
        ) : (
          <ul className="topology-attention-list">
            {attention.map((node) => (
              <li key={node.id} className="topology-attention-item" data-health={node.status}>
                {node.label} ({node.kind}) — {node.status}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
