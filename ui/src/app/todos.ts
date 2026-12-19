// The one list of everything the UI shows but the hub cannot do yet.
// docs/architecture/ui-todo.md repeats it as a table; this file is the source.

export interface Todo {
  /** Key used by `<TodoBadge id=...>`. */
  id: string
  /** The page the TODO appears on. */
  page: string
  /** What is missing, in plain words. */
  text: string
  /** What has to exist first; the same text the badge shows. */
  needs: string
  /** The roadmap section the feature comes from. */
  roadmap: string
}

export const TODOS: readonly Todo[] = [
  {
    id: 'dashboard-resources',
    page: 'Dashboard',
    text: 'Resource panels: host CPU and RAM, storage pools, WAN throughput',
    needs: '/api/resources',
    roadmap: 'Phase 2: UI (Dashboard)',
  },
  {
    id: 'dashboard-layout',
    page: 'Dashboard',
    text: 'Edit and save a dashboard layout',
    needs: 'server-side layouts',
    roadmap: 'Phase 2: UI (Views, Layouts)',
  },
  {
    id: 'console-checks',
    page: 'Console',
    text: 'Manual checks: ping, DNS, port, HTTP, TLS, traceroute',
    needs: '/api/checks',
    roadmap: 'Phase 2: UI (Manual mode)',
  },
  {
    id: 'console-chat',
    page: 'Console',
    text: 'Chat assistant with result cards and action buttons',
    needs: 'LLM provider and hub MCP',
    roadmap: 'Phase 2: UI (Chat panel)',
  },
  {
    id: 'runbooks-list',
    page: 'Runbooks',
    text: 'Runbook library and running a runbook step with a check',
    needs: '/api/runbooks and /api/checks',
    roadmap: 'Phase 2: UI (Guided runbooks)',
  },
  {
    id: 'logs-feed',
    page: 'Logs',
    text: 'Log search across all sources',
    needs: '/api/logs (roadmap Phase 3)',
    roadmap: 'Phase 3: Log intelligence and monitoring',
  },
  {
    id: 'cases-store',
    page: 'Cases',
    text: 'Case history: open, link checks, close',
    needs: 'cases store',
    roadmap: 'Case history',
  },
  {
    id: 'users-rbac',
    page: 'Users and roles',
    text: 'Sign-in, users, role changes',
    needs: 'auth and RBAC',
    roadmap: 'Users, roles and privileges',
  },
  {
    id: 'settings-instances',
    page: 'Settings',
    text: 'Adapter instances list and health',
    needs: '/api/instances',
    roadmap: 'Phase 2: UI',
  },
  {
    id: 'status-public',
    page: 'Status page',
    text: 'Choose which services show on the public status page',
    needs: 'public tiles setting',
    roadmap: 'Phase 2: UI (Views, Guest)',
  },
]
