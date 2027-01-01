# UI foundation spec (battle af-m2-ui)

Shared names for orders af-1006 to af-1008. Each order reads only the sections it names. The hub API these screens read is in `docs/architecture/hub-foundation-spec.md` section 5 (merged in battle af-m1-foundation).

## 0. Rules for every order
- Code in `ui/` only: React 19, TypeScript strict, function components and hooks, no class components.
- No new packages and no change to `ui/package-lock.json` or the dependency lists in `ui/package.json`. No router, no data-fetching or UI library: plain `fetch`, React state, CSS files.
- `ui/node_modules` is a read-only shared folder: Vite `cacheDir: '.vite'`, `--configLoader runner` on every vite/vitest command, vitest `fsModuleCache: false`.
- Tests: vitest + jsdom + Testing Library in `ui/src/**/*.test.tsx`. Tests never call the network: `fetch` is replaced with `vi.stubGlobal('fetch', ...)` returning fixture JSON from `ui/src/test/fixtures/`.
- Text from the API (service names, health detail) is shown as plain text only: never `dangerouslySetInnerHTML`, never as a URL target unless it is the service's own `url` field and starts with `http://` or `https://` (open with `rel="noreferrer noopener"`).
- Accessible by default: real `<button>`/`<a>` elements, labels on controls, health shown as text as well as colour.
- `cd ui && npm test` passes (eslint, tsc, vitest; quiet output).

## 1. Shell (af-1006)
- `ui/index.html`, `ui/vite.config.ts` (import `defineConfig` from `vitest/config`; plugin react; `cacheDir: '.vite'`; `server.host: '127.0.0.1'`; `server.proxy`: `/api` -> `http://127.0.0.1:8470`; `test.environment: 'jsdom'`, `test.fsModuleCache: false`, `test.setupFiles` for `@testing-library` cleanup if needed), `ui/tsconfig.json` (strict, `moduleResolution: "Bundler"`, `jsx: "react-jsx"`, `noEmit`, `isolatedModules`, `verbatimModuleSyntax`, `skipLibCheck`, `include: ["src"]`), `ui/src/vite-env.d.ts`.
- Scripts in `ui/package.json`: `dev` = `vite --configLoader runner`, `build` = `vite build --configLoader runner`, `test` = `eslint . --max-warnings=0 && tsc --noEmit && vitest run --passWithNoTests --configLoader runner`.
- `ui/eslint.config.js`: flat config, not type-aware; ignores `dist/`, `.vite/`, `node_modules/`; `@eslint/js` recommended; `typescript-eslint` recommended; `react-hooks` `rules-of-hooks` and `exhaustive-deps` as `error` for `**/*.{ts,tsx}`.
- `ui/src/main.tsx` (createRoot, `StrictMode`), `ui/src/app/App.tsx`: header with the title "AuraFarm" and a hub status line from `GET /api/health` ("Hub 0.1.0 · demo mode", or "Hub unreachable" on error); main area shows the Services page placeholder ("Services" heading).
- `ui/src/api/client.ts`: `getJson<T>(path: string, signal?: AbortSignal): Promise<T>`; non-2xx throws `ApiError` with `status` and the response's `detail` (if JSON) — the message is plain text.
- `ui/src/api/types.ts`: TypeScript types matching hub spec section 5 exactly: `HubHealth`, `HealthStatus` (`'up' | 'degraded' | 'down'`), `ServiceHealth`, `ServiceSummary`, `ServiceDetail` (adds `dependencies: {id, name, health_status}[]`), `Topology`.
- Styles: one `ui/src/app/app.css`; dark background, readable system font, CSS variables for the three health colours (`--health-up`, `--health-degraded`, `--health-down`, plus `--health-unknown` for `null`).

## 2. Services page (af-1007)
- `ui/src/services/ServicesPage.tsx`: loads `GET /api/services` once on mount (abort on unmount); states: loading ("Loading services…"), error ("Could not load services: <message>" and a Retry button that loads again), empty ("No services in the inventory"), list.
- Grouping: a `<select>` labelled "Group by" with `host` (default) and `category`; groups sorted by name, services inside sorted by name.
- `ServiceCard`: name, host, category, health badge (text `up` / `degraded` / `down` / `unknown` with the matching colour variable), `reason` and `detail` when present, and a link "Open" only when `url` passes the rule in section 0.
- Summary line above the groups: counts per health value, e.g. "6 up · 1 degraded · 1 down · 1 unknown" (zero counts omitted).
- `ui/src/test/fixtures/services.json`: a copy of the shape of the hub's demo response (at least one of each health value and one `null`).

## 3. Service detail (af-1008)
- Clicking a card's name (a `<button>`) opens a detail panel next to the list (on narrow screens below it) and loads `GET /api/services/{id}`; `encodeURIComponent` on the id. Escape key or a "Close" button closes it and returns focus to the card's button.
- The panel shows the service fields, its health (as on the card) and "Depends on": the dependencies in API order, each with its `health_status` badge; the first dependency that is `degraded` or `down` is marked (one without a health source is `unknown`, not a problem) "first problem in the chain" (text, not only colour). No dependencies: "No dependencies recorded".
- Loading, error (with Retry) and 404 ("This service is no longer in the inventory") states.
- Selected service id is kept in the URL hash (`#/service/<id>`), so a reload reopens it; an unknown id in the hash shows the 404 state.
- `ui/src/test/fixtures/service-detail.json`: a detail response with a chain of 3 dependencies, one `degraded`.
