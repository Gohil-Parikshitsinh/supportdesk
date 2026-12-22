/**
 * The three seeded demo tenants, for the public landing page's "Try the
 * demo" flow and the in-app demo tenant switcher (UI-103). Deliberately
 * separate from `@/mocks/fixtures` (which only exists when MSW mocks are
 * built in) so this keeps working in a production build that talks to a
 * real API seeded with the same three demo tenants.
 *
 * PENDING (backend): there is no read-only/"demo" API key scope yet --
 * only `admin` and `widget` (docs/CONTRACTS.md, docs/DECISIONS.md D-003).
 * Signing in to a demo tenant currently uses that tenant's seeded admin
 * key, same as the manual "paste a key" sign-in form already did before
 * this phase (see SignInPage's own demo-key hint) -- it is not rendered
 * as visible text here, and the UI labels every demo session clearly so
 * nobody mistakes it for a real production credential. A true read-only
 * demo scope, enforced by the backend so a public visitor truly cannot
 * mutate anything, is listed as a PENDING item for the API owner in the
 * PR description.
 */
export interface DemoTenant {
  slug: 'kapda-co' | 'carefirst-clinic' | 'quicklend'
  name: string
  blurb: string
  adminKey: string
}

export const DEMO_TENANTS: DemoTenant[] = [
  {
    slug: 'kapda-co',
    name: 'Kapda Co.',
    blurb: 'D2C apparel -- refunds, shipping and sizing questions.',
    adminKey: 'sd_live_demo_kapda_co_0000000000',
  },
  {
    slug: 'carefirst-clinic',
    name: 'CareFirst Clinic',
    blurb: 'Healthcare clinic -- appointments and insurance FAQs.',
    adminKey: 'sd_live_demo_carefirst_0000000000',
  },
  {
    slug: 'quicklend',
    name: 'QuickLend',
    blurb: 'Lending -- loan status, payments and collections.',
    adminKey: 'sd_live_demo_quicklend_0000000000',
  },
]

export function demoTenantForKey(apiKey: string | null): DemoTenant | null {
  if (!apiKey) return null
  return DEMO_TENANTS.find((t) => t.adminKey === apiKey) ?? null
}
