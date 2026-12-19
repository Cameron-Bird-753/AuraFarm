# UI TODO list

Everything the UI shows but the hub cannot do yet. The source is `ui/src/app/todos.ts`; this table repeats it. Each entry is shown in the UI as a `TodoBadge` and in the Settings page "Not built yet" table.

| id | page | what | needs | roadmap section |
|---|---|---|---|---|
| `dashboard-resources` | Dashboard | Resource panels: host CPU and RAM, storage pools, WAN throughput | `/api/resources` | Phase 2: UI (Dashboard) |
| `dashboard-layout` | Dashboard | Edit and save a dashboard layout | `server-side layouts` | Phase 2: UI (Views, Layouts) |
| `console-checks` | Console | Manual checks: ping, DNS, port, HTTP, TLS, traceroute | `/api/checks` | Phase 2: UI (Manual mode) |
| `console-chat` | Console | Chat assistant with result cards and action buttons | `LLM provider and hub MCP` | Phase 2: UI (Chat panel) |
| `runbooks-list` | Runbooks | Runbook library and running a runbook step with a check | `/api/runbooks and /api/checks` | Phase 2: UI (Guided runbooks) |
| `logs-feed` | Logs | Log search across all sources | `/api/logs (roadmap Phase 3)` | Phase 3: Log intelligence and monitoring |
| `cases-store` | Cases | Case history: open, link checks, close | `cases store` | Case history |
| `users-rbac` | Users and roles | Sign-in, users, role changes | `auth and RBAC` | Users, roles and privileges |
| `settings-instances` | Settings | Adapter instances list and health | `/api/instances` | Phase 2: UI |
| `status-public` | Status page | Choose which services show on the public status page | `public tiles setting` | Phase 2: UI (Views, Guest) |
