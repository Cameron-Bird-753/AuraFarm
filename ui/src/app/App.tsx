import { useEffect, useRef } from 'react'

import { CheckingSession, LoginPage, LoginUnavailable } from '../auth/LoginPage'
import { SessionProvider, useSession } from '../auth/useSession'
import { BackupsPage } from '../backups/BackupsPage'
import { ChangesPage } from '../backups/ChangesPage'
import { CasesPage } from '../cases/CasesPage'
import { ConsolePage } from '../console/ConsolePage'
import { DashboardPage } from '../dashboard/DashboardPage'
import { DiscoveryPage } from '../discovery/DiscoveryPage'
import { HubModeProvider } from '../data/useHubMode'
import { LogsPage } from '../logs/LogsPage'
import { RunbooksPage } from '../runbooks/RunbooksPage'
import { SettingsPage } from '../pages/SettingsPage'
import { StatusPage } from '../status/StatusPage'
import { ServicesPage } from '../services/ServicesPage'
import { TopologyPage } from '../topology/TopologyPage'
import { UsersPage } from '../users/UsersPage'
import { SampleDataProvider } from './SampleData'
import { Shell } from './Shell'
import { useHashRoute, type HashRoute } from './useHashRoute'
import './theme.css'
import './app.css'

function Page({ route }: { route: HashRoute }) {
  switch (route.page) {
    case 'dashboard':
      return (
        <>
          <h2>Dashboard</h2>
          <DashboardPage />
        </>
      )
    case 'services':
      return (
        <>
          <h2>Services</h2>
          <ServicesPage />
        </>
      )
    case 'topology':
      return (
        <>
          <h2>Topology</h2>
          <TopologyPage />
        </>
      )
    case 'discovery':
      return (
        <>
          <h2>Discovery</h2>
          <DiscoveryPage />
        </>
      )
    case 'backups':
      return (
        <>
          <h2>Backups</h2>
          <BackupsPage />
        </>
      )
    case 'changes':
      return (
        <>
          <h2>Changes</h2>
          <ChangesPage guest={route.guestId} />
        </>
      )
    case 'console':
      return (
        <>
          <h2>Console</h2>
          <ConsolePage />
        </>
      )
    case 'runbooks':
      return (
        <>
          <h2>Runbooks</h2>
          <RunbooksPage />
        </>
      )
    case 'logs':
      return (
        <>
          <h2>Logs</h2>
          <LogsPage />
        </>
      )
    case 'cases':
      return (
        <>
          <h2>Cases</h2>
          <CasesPage />
        </>
      )
    case 'users':
      return (
        <>
          <h2>Users and roles</h2>
          <UsersPage />
        </>
      )
    case 'settings':
      return (
        <>
          <h2>Settings</h2>
          <SettingsPage />
        </>
      )
    case 'status':
      return (
        <>
          <h2>Status</h2>
          <StatusPage />
        </>
      )
  }
}

/** The app, or what stands in front of it. The status page is open to everyone. */
function SignedInApp() {
  const route = useHashRoute()
  const { session } = useSession()
  const main = useRef<HTMLElement>(null)
  const before = useRef(session.state)

  // The login form is gone after a sign-in: go on at the page that replaced it.
  useEffect(() => {
    if (before.current === 'signed-out' && session.state === 'signed-in') {
      main.current?.focus()
    }
    before.current = session.state
  }, [session.state])

  if (session.state === 'checking') {
    return <CheckingSession />
  }
  if (session.state === 'unavailable') {
    return <LoginUnavailable />
  }
  if (session.state === 'signed-out' && route.page !== 'status') {
    return <LoginPage setupNeeded={session.setupNeeded} ended={session.ended} />
  }
  return (
    <SampleDataProvider>
      <Shell route={route} mainRef={main}>
        <Page route={route} />
      </Shell>
    </SampleDataProvider>
  )
}

/** Starts afresh when the hub is back: everything on the page was read, or not, before that. */
function FreshApp() {
  const { recoveries } = useSession()
  return (
    <HubModeProvider key={recoveries}>
      <SignedInApp />
    </HubModeProvider>
  )
}

export function App() {
  return (
    <SessionProvider>
      <FreshApp />
    </SessionProvider>
  )
}
