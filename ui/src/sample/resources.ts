import type { Resources } from '../data/types'

/** A smooth-looking 24-point series ending near `end`. */
function series(base: number, swing: number, phase: number): number[] {
  return Array.from({ length: 24 }, (_, index) =>
    Math.round(base + swing * Math.sin((index + phase) / 3.2)),
  )
}

/** Sample resource metrics for the demo lab (hosts from inventory/demo). */
export const SAMPLE_RESOURCES: Resources = {
  hosts: [
    {
      id: 'pve1',
      name: 'pve1',
      cpuPct: 34,
      ramUsedGb: 41,
      ramTotalGb: 64,
      cpuHistory: series(34, 12, 0),
    },
    {
      id: 'pve2',
      name: 'pve2',
      cpuPct: 58,
      ramUsedGb: 92,
      ramTotalGb: 128,
      cpuHistory: series(55, 15, 5),
    },
  ],
  pools: [
    { id: 'tank', name: 'tank', host: 'truenas', usedTb: 14.2, totalTb: 24, health: 'ONLINE' },
    { id: 'scratch', name: 'scratch', host: 'truenas', usedTb: 1.7, totalTb: 2, health: 'DEGRADED' },
  ],
  wan: { status: 'up', inMbps: 212, outMbps: 38, inHistory: series(200, 60, 2) },
}
