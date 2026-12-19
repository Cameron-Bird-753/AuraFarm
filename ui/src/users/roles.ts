// The role matrix from docs/architecture/roadmap.md, section "Users, roles and
// privileges". It is a built-in constant, not sample data: it shows in both modes.

export const TIERS = ['View', 'Diagnose', 'Operate', 'Configure', 'Admin'] as const

export interface Role {
  name: string
  who: string
  /** What the role may do per tier, in the order of TIERS. */
  grants: readonly [string, string, string, string, string]
}

export const ROLES: readonly Role[] = [
  {
    name: 'Owner',
    who: 'You',
    grants: ['All', 'All', 'All, with confirmation', 'All, with confirmation', 'Yes'],
  },
  {
    name: 'Operator',
    who: 'Trusted co-admin',
    grants: ['All', 'All', 'All, with confirmation', 'No', 'No'],
  },
  {
    name: 'Developer',
    who: 'You or Claude/IDE in dev sessions',
    grants: ['All', 'All', 'Staging only', 'Dry-run only', 'No'],
  },
  {
    name: 'Household',
    who: 'Family members',
    grants: [
      'Their dashboards and HA areas',
      'Basic checks ("is the internet down?")',
      'Own HA devices only',
      'No',
      'No',
    ],
  },
  {
    name: 'Guest / Kiosk',
    who: 'Wall tablet, visitors',
    grants: ['Status page only', 'No', 'No', 'No', 'No'],
  },
  {
    name: 'AI agent',
    who: 'Chat assistant and automations',
    grants: [
      'Same as the signed-in user',
      'Same as the signed-in user',
      'Same as the signed-in user, never above',
      'No',
      'No',
    ],
  },
]
