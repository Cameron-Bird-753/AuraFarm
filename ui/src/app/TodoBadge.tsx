import { TODOS } from './todos'

interface TodoBadgeProps {
  /** What is missing, written plainly, e.g. `/api/checks`. Same text as the todos.ts entry. */
  needs: string
  /** A key from the TODOS list in `todos.ts`. */
  id: string
}

/**
 * A small outlined "TODO: needs ..." badge. The title holds the full text of
 * the TODO list entry, and the text is read out by screen readers.
 */
export function TodoBadge({ needs, id }: TodoBadgeProps) {
  const todo = TODOS.find((entry) => entry.id === id)
  const title = todo === undefined ? `TODO: needs ${needs}` : `TODO: ${todo.text} (needs ${needs})`
  return (
    <span className="todo-badge" data-todo={id} title={title}>
      TODO: needs {needs}
    </span>
  )
}
