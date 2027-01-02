import { describe, expect, it } from 'vitest'

import { parseHash } from './useHashRoute'

describe('parseHash', () => {
  it.each(['', '#', '#/', '#/nope', '#/services/extra'])('maps %j to the Dashboard', (hash) => {
    expect(parseHash(hash)).toEqual({ page: 'dashboard' })
  })

  it('maps #/services to Services without an open service', () => {
    expect(parseHash('#/services')).toEqual({ page: 'services', serviceId: null })
  })

  it('maps #/service/<id> to Services with the decoded id', () => {
    expect(parseHash('#/service/media%2Fshare')).toEqual({
      page: 'services',
      serviceId: 'media/share',
    })
  })

  it('maps #/changes and #/changes/<id> to Changes with the decoded guest', () => {
    expect(parseHash('#/changes')).toEqual({ page: 'changes', guestId: null })
    expect(parseHash('#/changes/proxmox%3Apve%3Avm%2F100')).toEqual({
      page: 'changes',
      guestId: 'proxmox:pve:vm/100',
    })
  })

  it('leaves what follows a question mark to the page', () => {
    expect(parseHash('#/logs?q=a/b&severity=error')).toEqual({ page: 'logs' })
  })

  it.each([
    'topology',
    'discovery',
    'backups',
    'console',
    'runbooks',
    'logs',
    'cases',
    'users',
    'settings',
    'status',
  ])('maps #/%s to its page', (page) => {
    expect(parseHash(`#/${page}`)).toEqual({ page })
  })
})
