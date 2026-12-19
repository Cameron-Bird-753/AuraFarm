import type { ReactNode } from 'react'

import { TodoBadge } from '../app/TodoBadge'

interface PlaceholderProps {
  children?: ReactNode
}

/** Pages that are only a shell so far; each is filled in by a later task. */
export function LogsPlaceholder() {
  return (
    <>
      <p className="page-note">Logs are not built yet.</p>
      <TodoBadge needs="/api/logs (roadmap Phase 3)" id="logs-feed" />
    </>
  )
}

export function CasesPlaceholder() {
  return (
    <>
      <p className="page-note">Cases are not built yet.</p>
      <TodoBadge needs="cases store" id="cases-store" />
    </>
  )
}

export function UsersPlaceholder() {
  return (
    <>
      <p className="page-note">Users and roles are not built yet.</p>
      <TodoBadge needs="auth and RBAC" id="users-rbac" />
    </>
  )
}

export function StatusPlaceholder({ children }: PlaceholderProps) {
  return (
    <>
      <p className="page-note">The public status page is not built yet.</p>
      <TodoBadge needs="public tiles setting" id="status-public" />
      {children}
    </>
  )
}
