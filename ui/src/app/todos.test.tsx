import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { TodoBadge } from './TodoBadge'
import { TODOS } from './todos'

// Every non-test component source, as raw text.
const SOURCES = import.meta.glob(['../**/*.tsx', '!../**/*.test.tsx'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

interface Use {
  id: string
  needs: string | null
}

function attribute(tag: string, name: string): string | null {
  const match = new RegExp(`\\b${name}=(?:"([^"]*)"|\\{'([^']*)'\\})`).exec(tag)
  return match === null ? null : (match[1] ?? match[2] ?? null)
}

function badgeUses(): Use[] {
  const uses: Use[] = []
  for (const source of Object.values(SOURCES)) {
    for (const tag of source.match(/<TodoBadge\b[^>]*?\/>/gs) ?? []) {
      const id = attribute(tag, 'id')
      if (id !== null) {
        uses.push({ id, needs: attribute(tag, 'needs') })
      }
    }
  }
  return uses
}

describe('todos', () => {
  const uses = badgeUses()

  it('finds the badges in the sources', () => {
    expect(uses.length).toBeGreaterThan(0)
  })

  it('has unique ids', () => {
    const ids = TODOS.map((todo) => todo.id)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('only uses ids that exist in the list', () => {
    const known = new Set(TODOS.map((todo) => todo.id))
    for (const use of uses) {
      expect(known.has(use.id), `unknown TodoBadge id ${use.id}`).toBe(true)
    }
  })

  it('uses every id at least once', () => {
    const used = new Set(uses.map((use) => use.id))
    for (const todo of TODOS) {
      expect(used.has(todo.id), `TODO ${todo.id} is not used`).toBe(true)
    }
  })

  it('writes the same needs text as the list', () => {
    for (const use of uses) {
      const todo = TODOS.find((entry) => entry.id === use.id)
      if (use.needs !== null) {
        expect(use.needs).toBe(todo?.needs)
      }
    }
  })

  it('renders the needs text and a title', () => {
    render(<TodoBadge id="console-checks" needs="/api/checks" />)
    const badge = screen.getByText('TODO: needs /api/checks')
    expect(badge.getAttribute('title')).toContain('/api/checks')
  })
})
