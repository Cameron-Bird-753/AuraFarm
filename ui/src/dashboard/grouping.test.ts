import { describe, expect, it } from 'vitest'

import type { ServiceSummary, Topology } from '../api/types'
import services from '../test/fixtures/services.json'
import topology from '../test/fixtures/topology.json'
import { groupServices, NO_VLAN, vlansOfHost } from './grouping'

const SERVICES = services as ServiceSummary[]
const TOPOLOGY = topology as Topology

function names(groups: { name: string }[]): string[] {
  return groups.map((group) => group.name)
}

describe('groupServices', () => {
  it('groups by host, sorted by name', () => {
    const groups = groupServices(SERVICES, 'host', TOPOLOGY)
    expect(names(groups)).toEqual(['homeassistant', 'opnsense', 'pve1', 'pve2', 'truenas'])
  })

  it('groups by category', () => {
    const groups = groupServices(SERVICES, 'category', TOPOLOGY)
    expect(names(groups)).toEqual(['automation', 'docs', 'media', 'network', 'storage'])
  })

  it('puts a service under every VLAN its host is in', () => {
    const groups = groupServices(SERVICES, 'vlan', TOPOLOGY)
    expect(names(groups)).toEqual(['Guests', 'Services', 'Users'])
    const users = groups.find((group) => group.name === 'Users')
    expect(users?.services.map((service) => service.id)).toEqual(['dns', 'docs', 'firewall', 'media'])
    // the firewall host is in three VLANs, so the firewall service is in three groups
    expect(groups.filter((group) => group.services.some((s) => s.id === 'firewall'))).toHaveLength(3)
  })

  it('uses "No VLAN" last for hosts in no VLAN, and for a missing topology', () => {
    const orphan: ServiceSummary = { ...SERVICES[0], id: 'x', name: 'Alpha', host: 'nowhere' }
    expect(names(groupServices([orphan, ...SERVICES], 'vlan', TOPOLOGY)).at(-1)).toBe(NO_VLAN)
    expect(names(groupServices(SERVICES, 'vlan', null))).toEqual([NO_VLAN])
  })
})

describe('vlansOfHost', () => {
  it('reads in_vlan edges of the host', () => {
    expect(vlansOfHost('truenas', TOPOLOGY)).toEqual(['Services'])
    expect(vlansOfHost('unknown', TOPOLOGY)).toEqual([])
    expect(vlansOfHost('pve1', null)).toEqual([])
  })
})
