import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { HealthStatus } from '../api/types'
import { HealthBadge } from './HealthBadge'

const CASES: ReadonlyArray<readonly [HealthStatus | null, string]> = [
  ['up', 'up'],
  ['degraded', 'degraded'],
  ['down', 'down'],
  [null, 'unknown'],
]

describe('HealthBadge', () => {
  it.each(CASES)('shows the text and colour key for %s', (status, text) => {
    render(<HealthBadge status={status} />)

    const badge = screen.getByText(text)
    expect(badge.getAttribute('data-health')).toBe(text)
  })
})
