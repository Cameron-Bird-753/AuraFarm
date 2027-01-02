import type { ReactNode, Ref } from 'react'

import { useWriteLimit } from '../auth/limits'
import { UserBar } from '../auth/UserBar'
import { useHubState } from '../data/useHubMode'
import { useShowsSampleData } from './SampleData'
import { shortTime } from './time'
import type { HashRoute } from './useHashRoute'

interface NavLink {
  page: HashRoute['page']
  label: string
  href: string
  icon: string
}

interface NavGroup {
  title: string
  links: readonly NavLink[]
}

/** The sidebar groups, in order, with the page each link shows. */
export const NAV_GROUPS: readonly NavGroup[] = [
  {
    title: 'Overview',
    links: [
      { page: 'dashboard', label: 'Dashboard', href: '#/', icon: '▦' },
      { page: 'services', label: 'Services', href: '#/services', icon: '☰' },
      { page: 'topology', label: 'Topology', href: '#/topology', icon: '⌘' },
      { page: 'discovery', label: 'Discovery', href: '#/discovery', icon: '⌕' },
      { page: 'backups', label: 'Backups', href: '#/backups', icon: '⛁' },
    ],
  },
  {
    title: 'Troubleshoot',
    links: [
      { page: 'changes', label: 'Changes', href: '#/changes', icon: '↻' },
      { page: 'console', label: 'Console', href: '#/console', icon: '>' },
      { page: 'runbooks', label: 'Runbooks', href: '#/runbooks', icon: '✓' },
      { page: 'logs', label: 'Logs', href: '#/logs', icon: '≡' },
      { page: 'cases', label: 'Cases', href: '#/cases', icon: '▤' },
    ],
  },
  {
    title: 'Admin',
    links: [
      { page: 'users', label: 'Users and roles', href: '#/users', icon: '☺' },
      { page: 'settings', label: 'Settings', href: '#/settings', icon: '⚙' },
    ],
  },
  {
    title: 'Public',
    links: [{ page: 'status', label: 'Status page', href: '#/status', icon: '●' }],
  },
]

/** Pages whose data the hub gives to admins only. */
const ADMIN_PAGES: readonly HashRoute['page'][] = ['users', 'logs']

/** What the top bar and the Settings page say about the hub. */
export function hubStatusText(hub: ReturnType<typeof useHubState>): string {
  switch (hub.state) {
    case 'checking':
      return 'Checking hub…'
    case 'up':
      return hub.oldNews === null
        ? `Hub ${hub.health.version} · ${hub.health.mode} mode`
        : `Checking hub, last news ${shortTime(hub.oldNews)}`
    case 'down':
      return hub.lastNews === null
        ? 'Hub unreachable'
        : `Hub not answering, last news ${shortTime(hub.lastNews)}`
  }
}

function TopBar({ guest }: { guest: boolean }) {
  const hub = useHubState()
  const sample = useShowsSampleData()
  const mode = hub.state === 'up' ? hub.health.mode : null
  return (
    <header className="top-bar">
      <h1 className="app-title">AuraFarm</h1>
      {!guest && (
        <>
          <p
            className="hub-status"
            data-state={hub.state === 'up' && hub.oldNews !== null ? 'checking' : hub.state}
            aria-live="polite"
          >
            {hubStatusText(hub)}
          </p>
          {mode === 'demo' && (
            <span className="pill" data-kind="demo">
              DEMO
            </span>
          )}
          {mode === 'live' && (
            <span className="pill" data-kind="live">
              LIVE
            </span>
          )}
        </>
      )}
      {sample && (
        <span className="pill" data-kind="sample">
          sample data
        </span>
      )}
      {!guest && <UserBar />}
    </header>
  )
}

/**
 * The page frame: sidebar (a `nav` named Main), top bar and main area. The
 * guest view (status page) has no sidebar and none of the admin status; it
 * still says when it shows sample data.
 */
export function Shell({
  route,
  mainRef,
  children,
}: {
  route: HashRoute
  /** The main area, for whoever has to move the focus there. */
  mainRef?: Ref<HTMLElement>
  children: ReactNode
}) {
  const guest = route.page === 'status'
  const viewer = useWriteLimit() === 'viewer'
  return (
    <div className={guest ? 'shell shell-guest' : 'shell'}>
      <TopBar guest={guest} />
      {!guest && (
        <div className="side-bar">
          <nav className="side-nav" aria-label="Main">
            {NAV_GROUPS.map((group) => (
              <div key={group.title}>
                <p className="side-group-title">{group.title}</p>
                <ul className="side-group">
                  {group.links.filter(({ page }) => !viewer || !ADMIN_PAGES.includes(page)).map((link) => (
                    <li key={link.page}>
                      <a
                        href={link.href}
                        aria-current={route.page === link.page ? 'page' : undefined}
                      >
                        <span className="side-icon" aria-hidden="true">
                          {link.icon}
                        </span>
                        <span className="side-label">{link.label}</span>
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
        </div>
      )}
      <main ref={mainRef} className="app-main" tabIndex={-1}>
        {children}
      </main>
    </div>
  )
}
