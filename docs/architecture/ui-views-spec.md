# UI views spec (battle af-m4-views)

Shared names for orders af-1012 to af-1014. Each order reads only the sections it names. The hub API: `docs/architecture/hub-foundation-spec.md` section 5 (`GET /api/topology`) and `docs/architecture/hub-store-spec.md` sections 2 and 3 (history, discovery; merged in battle af-m3-store).

## 0. Rules for every order
- The rules of `docs/architecture/ui-foundation-spec.md` section 0 apply unchanged: `ui/` only, React 19, TypeScript strict, no new packages (no router, no graph or chart library), plain `fetch` through `getJson`, API text as plain text only, accessible controls, health as text as well as colour, tests stub `fetch` with fixtures from `ui/src/test/fixtures/`, `cd ui && npm test` passes with quiet output.
- New API types go into `ui/src/api/types.ts`, matching the hub JSON field names and nullability exactly.
- Every page loads its data on mount, keeps it up to date (`ui-foundation-spec.md` section 4), aborts on unmount, and has loading, error (message plus Retry) and empty states, as the Services page does. Messages are plain words: `ui/src/api/client.ts` writes what is wrong and what to check, `ui/src/services/reasons.ts` explains the adapters' error codes.

## 1. Navigation and topology (af-1012)
- Hash routes, no router library: `#/` and `#/service/<id>` = Services (the detail panel keeps working exactly as today), `#/topology` = Topology, `#/discovery` = Discovery (af-1014 fills the page; until then a placeholder heading "Discovery"). An empty or unknown hash = Services. A small hook (e.g. `useHashRoute`) listens to `hashchange`.
- Header nav: three links (`<a href="#/">Services</a>`, `#/topology`, `#/discovery`) with `aria-current="page"` on the current one.
- Topology page (`ui/src/topology/TopologyPage.tsx`): loads `GET /api/topology` and draws an inline `<svg>` with a layered layout computed in a pure function `layoutTopology(topology) -> {nodes: {id, x, y, ...}[], edges: ...}`: column 1 VLANs, column 2 hosts, column 3 services; inside a column nodes sorted by label; fixed spacing; the svg `viewBox` fits the tallest column. Edges are lines from the dependent node to the node it needs (`in_vlan`, `runs_on`, `depends_on`; `depends_on` drawn dashed). Node fill uses the health colour variables (`--health-up`, ..., `unknown` -> `--health-unknown`); each node shows its label and status as text (`<title>` plus a visible text line).
- Each node is focusable (`tabIndex=0`, `role="button"`, `aria-label` "<label>, <kind>, <status>"); Enter or click on a service node goes to `#/service/<id>` (the id after the `service:` prefix, with `encodeURIComponent` as `ServicesPage.tsx` does); host and VLAN nodes are not links.
- A text list under the svg ("Nodes needing attention") lists nodes whose status is `degraded` or `down`, so the information is not only in the picture.
- Tests that set the hash reset it in `beforeEach` (as `ServicesPage.test.tsx` does). A status shown both in `<title>` and as visible text appears twice in the DOM: query by `aria-label` or `within`.
- Fixture `ui/src/test/fixtures/topology.json` in the shape of the hub's demo response (at least 2 VLANs, 3 hosts, 4 services, one `down`, one `degraded`, one `unknown`).

## 2. History in the service detail (af-1013)
- `ServiceDetailPanel` gets a section "Recent health" that loads `GET /api/services/{id}/history?limit=20` (`encodeURIComponent` on the id) after the detail loads.
- Shows events newest first: a health badge (as on the card), the reason, the detail as plain text, and the time `checked_at` as a `<time dateTime=...>` element with a short local text (`toLocaleString()`).
- States: loading ("Loading history…"), error ("History unavailable: <message>" with Retry; the hub's own 503 `store not open` shows "History is not being recorded", a proxy's 503 does not), no instance (`instance: null`: "No health source for this service"), no events ("No health changes recorded yet").
- Fixture `ui/src/test/fixtures/service-history.json` with 3 events (down, degraded, up).

## 3. Discovery page (af-1014)
- `ui/src/discovery/DiscoveryPage.tsx` at `#/discovery`: loads `GET /api/discovery`; a "Run again" button reloads it.
- Shows the `checked_at` time, the `matched` count, and three sections: "Found by adapters, not in the inventory" (`new`, grouped by `kind`, each row id, name, instance), "In the inventory, not found" (`missing`: item and entity), "Adapters that could not be read" (`errors`: instance and reason). An empty section shows "None". The page says once, in plain text: "Proposals only: the inventory YAML is never changed by the hub."
- A "Copy as YAML" button per `new` row is out of scope (later).
- Fixture `ui/src/test/fixtures/discovery.json` with 3 `new` entities of 2 kinds, 1 `missing`, 1 `errors` entry.
