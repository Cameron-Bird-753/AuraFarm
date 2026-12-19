import { ConsolePage } from '../console/ConsolePage'
import { DashboardPage } from '../dashboard/DashboardPage'
import { DiscoveryPage } from '../discovery/DiscoveryPage'
import { HubModeProvider } from '../data/useHubMode'
import {
  CasesPlaceholder,
  LogsPlaceholder,
  StatusPlaceholder,
  UsersPlaceholder,
} from '../pages/PlaceholderPage'
import { RunbooksPage } from '../runbooks/RunbooksPage'
import { SettingsPage } from '../pages/SettingsPage'
import { ServicesPage } from '../services/ServicesPage'
import { TopologyPage } from '../topology/TopologyPage'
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
          <LogsPlaceholder />
        </>
      )
    case 'cases':
      return (
        <>
          <h2>Cases</h2>
          <CasesPlaceholder />
        </>
      )
    case 'users':
      return (
        <>
          <h2>Users and roles</h2>
          <UsersPlaceholder />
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
          <StatusPlaceholder />
        </>
      )
  }
}

export function App() {
  const route = useHashRoute()
  return (
    <HubModeProvider>
      <SampleDataProvider>
        <Shell route={route}>
          <Page route={route} />
        </Shell>
      </SampleDataProvider>
    </HubModeProvider>
  )
}
