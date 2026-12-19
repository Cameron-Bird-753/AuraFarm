import type { ReactNode } from 'react'

import { TodoBadge } from '../app/TodoBadge'

interface PlaceholderProps {
  children?: ReactNode
}

/** Pages that are only a shell so far; each is filled in by a later task. */
export function DashboardPlaceholder() {
  return (
    <>
      <p className="page-note">The dashboard is not built yet.</p>
      <TodoBadge needs="/api/resources" id="dashboard-resources" />{' '}
      <TodoBadge needs="server-side layouts" id="dashboard-layout" />
    </>
  )
}

export function ConsolePlaceholder() {
  return (
    <>
      <p className="page-note">The troubleshooting console is not built yet.</p>
      <TodoBadge needs="/api/checks" id="console-checks" />{' '}
      <TodoBadge needs="LLM provider and hub MCP" id="console-chat" />
    </>
  )
}

export function RunbooksPlaceholder() {
  return (
    <>
      <p className="page-note">Runbooks are not built yet.</p>
      <TodoBadge needs="/api/runbooks and /api/checks" id="runbooks-list" />
    </>
  )
}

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
