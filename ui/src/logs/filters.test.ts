import { describe, expect, it } from 'vitest'

import { filtersFromHash, hashFromFilters, NO_FILTERS, queryFromFilters } from './filters'

const NOW = Date.parse('2027-01-01T12:00:00Z')

describe('log filters', () => {
  it('come back from the address as they were', () => {
    const filters = {
      range: 'custom',
      from: '2027-01-01T10:00:00.000Z',
      to: '',
      service: 'a/b',
      host: '10.0.0.1',
      severity: 'error',
      q: '50% & ?#',
      view: 'groups',
    } as const

    expect(filtersFromHash(hashFromFilters(filters))).toEqual(filters)
    expect(hashFromFilters(NO_FILTERS)).toBe('#/logs')
  })

  it.each([
    '#/logs',
    '#/logs?',
    '#/other?q=x',
    '#/logs?range=5y&severity=loud&view=x',
    '#/logs?range=constructor&from=2027-01-01',
  ])('ignores what makes no sense in %s', (hash) => {
    expect(filtersFromHash(hash)).toEqual(NO_FILTERS)
  })

  it('leaves out a time that is none, and text that the hub would refuse', () => {
    expect(filtersFromHash('#/logs?range=custom&from=soon').from).toBe('')
    expect(filtersFromHash(`#/logs?q=${'x'.repeat(500)}`).q).toHaveLength(200)
  })

  it('become a query for the hub', () => {
    const query = (changes: object) =>
      Object.fromEntries(queryFromFilters({ ...NO_FILTERS, ...changes }, NOW))

    expect(query({})).toEqual({})
    expect(query({ range: '15m', q: ' x ' })).toEqual({ since: '2027-01-01T11:45:00.000Z', q: 'x' })
    expect(query({ range: 'custom', to: '2027-01-01T10:00:00.000Z' })).toEqual({
      until: '2027-01-01T10:00:00.000Z',
    })
  })
})
