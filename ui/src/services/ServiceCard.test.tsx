import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { HealthStatus, ServiceSummary } from '../api/types'
import { ServiceCard } from './ServiceCard'

const CHECKED_AT = '2026-12-06T00:00:00+00:00'

/** A service summary with test defaults; override one field per test. */
function service(overrides: Partial<ServiceSummary> = {}): ServiceSummary {
  return {
    id: 'dns',
    name: 'DNS',
    host: 'pve1',
    category: 'network',
    url: null,
    ports: [53],
    entity: 'demo:pve1:vm/101',
    health: { status: 'up', reason: null, detail: null, checked_at: CHECKED_AT },
    ...overrides,
  }
}

function withHealth(
  status: HealthStatus,
  extra: { reason?: string | null; detail?: string | null } = {},
): ServiceSummary {
  return service({
    health: {
      status,
      reason: extra.reason ?? null,
      detail: extra.detail ?? null,
      checked_at: CHECKED_AT,
    },
  })
}

/** Render a card with a no-op open handler unless a test passes its own. */
function renderCard(serviceSummary: ServiceSummary, onOpen = vi.fn()) {
  return render(<ServiceCard service={serviceSummary} onOpen={onOpen} />)
}

describe('ServiceCard', () => {
  it('shows the name, host, category and health badge', () => {
    renderCard(service())

    expect(screen.getByRole('heading', { name: 'DNS' })).toBeDefined()
    expect(screen.getByText('pve1')).toBeDefined()
    expect(screen.getByText('network')).toBeDefined()
    expect(screen.getByText('up').getAttribute('data-health')).toBe('up')
  })

  it('opens the panel from the name button with the service id', async () => {
    const onOpen = vi.fn()
    renderCard(service(), onOpen)

    await userEvent.setup().click(screen.getByRole('button', { name: 'DNS' }))

    expect(onOpen).toHaveBeenCalledWith('dns')
  })

  it('shows each health value as text', () => {
    const { rerender } = renderCard(withHealth('up'))
    expect(screen.getByText('up')).toBeDefined()

    rerender(<ServiceCard service={withHealth('degraded')} onOpen={vi.fn()} />)
    expect(screen.getByText('degraded')).toBeDefined()

    rerender(<ServiceCard service={withHealth('down')} onOpen={vi.fn()} />)
    expect(screen.getByText('down')).toBeDefined()

    rerender(<ServiceCard service={service({ health: null })} onOpen={vi.fn()} />)
    expect(screen.getByText('unknown')).toBeDefined()
  })

  it('shows the reason and detail when present', () => {
    renderCard(withHealth('degraded', { reason: 'slow disk', detail: 'read latency 120 ms' }))

    expect(screen.getByText('Reason: slow disk')).toBeDefined()
    expect(screen.getByText('read latency 120 ms')).toBeDefined()
  })

  it('renders a detail containing HTML as plain text', () => {
    const { container } = renderCard(
      withHealth('down', { detail: '<b>bold</b> not markup' }),
    )

    expect(screen.getByText('<b>bold</b> not markup')).toBeDefined()
    expect(container.querySelector('b')).toBeNull()
  })

  it('links "Open" for an http or https url with safe rel', () => {
    const { rerender } = renderCard(service({ url: 'http://pve1:3000' }))

    const link = screen.getByRole('link', { name: 'Open' })
    expect(link.getAttribute('href')).toBe('http://pve1:3000')
    expect(link.getAttribute('rel')).toBe('noreferrer noopener')

    rerender(<ServiceCard service={service({ url: 'https://pve1:3000' })} onOpen={vi.fn()} />)
    expect(screen.getByRole('link', { name: 'Open' }).getAttribute('href')).toBe(
      'https://pve1:3000',
    )
  })

  it('does not link a javascript: url', () => {
    const { container } = renderCard(service({ url: 'javascript:alert(1)' }))

    expect(screen.queryByRole('link', { name: 'Open' })).toBeNull()
    expect(container.querySelector('a')).toBeNull()
  })

  it('does not link a null url', () => {
    const { container } = renderCard(service({ url: null }))

    expect(screen.queryByRole('link', { name: 'Open' })).toBeNull()
    expect(container.querySelector('a')).toBeNull()
  })
})
