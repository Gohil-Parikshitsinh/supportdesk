# SupportDesk Design Plan (Phase 3: Frontend)

## 1. Users and jobs

### Tenant admin
Sets up and tunes the AI agent for their business, then watches it work.
- **Flow: onboarding.** Sign in with an admin API key → upload policy
  documents to the knowledge base → write/validate/activate the agent
  config YAML → import tools from an OpenAPI spec → set up a webhook →
  try it in the Chat playground.
- **Flow: day-to-day.** Check Overview for volume/escalations → skim the
  handoff inbox or jump into a conversation → tweak config and re-activate
  → check webhook delivery health → rotate/issue API keys.

### Human support agent
Works the queue of conversations the bot escalated.
- **Flow: handle a handoff.** Open Handoff inbox → see queue sorted by
  wait time, each with escalation reason + bot confidence → claim one →
  read the full transcript (citations + tool verdicts already visible) →
  reply → resolve (optionally hand back to the bot for routine follow-up).

### End customer
Chats with the business through a widget embedded on the tenant's site.
- **Flow: ask, maybe escalate.** Open the bubble → ask a question → bot
  answers with citations / performs an allowed action → if the bot isn't
  confident or a rule requires it, sees "connecting you to a human" and a
  live agent takes over in the same thread.

## 2. Screen list

| Screen | Purpose | Main components | Data shown | Empty | Loading | Error |
|---|---|---|---|---|---|---|
| Sign in (`/sign-in`) | Enter admin API key | `ApiKeyForm` | — | — | spinner on submit | invalid-key banner |
| Styleguide (`/styleguide`) | Living token/component reference | every token swatch + each `ui/*` component in both states | — | n/a | n/a | n/a |
| Overview (`/`) | At-a-glance health of the agent | `UsageCard`×4, `UsageChart` (recharts), `RecentEscalations` | conversations, resolution rate, escalations, tool calls, last-14-days line chart | "No activity yet" illustration | skeleton cards | retry banner |
| Knowledge base (`/knowledge-base`) | Manage source documents + try retrieval | `DropZone`, `DocumentTable` (polls while `processing`), `DeleteConfirmDialog`, `SearchPlayground` | filename, status, pages/chunks, uploaded-at; search: ranked chunks with lexical/vector/rrf/rerank scores + citation label | "No documents yet, drop one to start" | row skeletons | row-level error + retry |
| Agent config (`/config`) | Edit & publish the policy YAML | Monaco editor, `ValidationMarkers`, `VersionList`, `DiffDialog`, `ActivateConfirm` | YAML text, inline errors/warnings, version history, diff vs. active | starter YAML template | editor skeleton | inline error list |
| Tools (`/tools`) | Manage callable tools | `ImportPanel` (URL/paste), `ImportReport`, `ToolTable`, `SecretDialog`, `SchemaViewer` | tool name, method, enabled, description, last secret-set date, JSON schema | "Import an OpenAPI spec to add tools" | table skeleton | import-report error list |
| Webhooks (`/webhooks`) | Outbound event delivery | `WebhookForm`, `SecretOnceDialog`, `DeliveriesTable`, "Send test" button | endpoint URL, events subscribed, delivery status/attempts/last error | "No webhooks configured" | table skeleton | delivery error badges |
| API keys (`/api-keys`) | Issue/revoke keys | `CreateKeyDialog` (shown-once), `KeyTable` | name, type (admin/widget), prefix, scopes, created/revoked | "No keys yet" (impossible — sign-in key always exists) | table skeleton | inline error |
| Conversations (`/conversations`) | Browse all conversations | `StatusFilterTabs`, `ConversationList` | id, customer, status, last message, escalation flag | "No conversations yet" | list skeleton | retry banner |
| Conversation detail (`/conversations/:id`) | Read a transcript | `Transcript`, `CitationChip`, `ActionVerdictBadge` | messages, citations, tool calls + verdict/reason | n/a (404 if missing) | transcript skeleton | retry banner |
| Handoff inbox (`/handoffs`) | Work escalated conversations | `HandoffQueue`, `Transcript`, `ReplyBox`, claim/resolve/hand-back actions | reason, confidence, wait time, claimed-by | "Queue is empty — nice work" | queue skeleton | retry banner |
| Chat playground (`/playground`) | Demo the bot as a customer | `ChatPanel` (same engine as widget, over mocked WS) | streamed tokens, citations, verdicts, handoff banner | "Say hello to start" | connecting indicator | reconnect banner |
| 404 (`*`) | Unknown route | — | — | — | — | — |

Shared primitives used across the above: `AppShell` (sidebar + topbar),
`Toaster`, `ErrorBoundary`, `EmptyState`, `StatusBadge` (maps
ready/processing/failed and allow/deny/escalate to colour+icon),
`ConfirmDialog`, `CopyButton` (secrets, shown once, never re-fetchable).

## 3. Visual direction

Calm, dense, professional B2B tool — closer to Linear/Intercom's own admin
surfaces than a generic admin template: tight spacing, quiet borders
instead of heavy shadows, state communicated primarily through colour +
icon rather than decoration.

- **Accent**: indigo (`oklch` hue ~265), used only for primary actions,
  active nav, focus rings and links — never for large fills. (P3-001)
- **Neutral scale**: the existing shadcn "neutral" oklch grey scale is
  kept as-is (zero chroma), since it's already the calm, non-colorful base
  this plan wants. (P3-002)
- **Fonts**: Inter for UI text, JetBrains Mono for YAML/JSON/keys/IDs.
  Both self-hosted (`@fontsource`) — no runtime call to Google Fonts, so
  the app works offline/in CI. (P3-003)
- **Spacing/radius**: 4px base spacing scale (Tailwind default), radius
  kept at the existing `--radius: 0.625rem` (10px) for cards/inputs, 6px
  for badges/chips — consistent with the already-established shadcn
  tokens, just reused rather than reinvented. (P3-004)
- **Status colours** (new CSS variables, defined for both themes):
  - Document status: `--status-ready` (green), `--status-processing`
    (amber, pulsing dot), `--status-failed` (red), `--status-uploaded`
    (neutral/blue-grey).
  - Verdict: `--verdict-allow` (green), `--verdict-deny` (red),
    `--verdict-escalate` (amber).
  These reuse the same hue family as `--success`/`--destructive` already
  in `index.css`, plus one new amber for "processing"/"escalate" so all
  three tri-states (ready/processing/failed, allow/deny/escalate) share
  one green/amber/red vocabulary across the whole app. (P3-005)
- **Light and dark mode**: both fully defined via CSS variables (extending
  the existing `:root`/`.dark` blocks); a `ThemeProvider` persists the
  choice in `localStorage` and defaults to `prefers-color-scheme`. Toggle
  lives in the app shell topbar and on `/styleguide`.

## 4. Pending-backend contract notes

Phase 1/2/4/5 endpoints are mocked via MSW per `web/src/api/pending.ts` and
`web/src/mocks/handlers/*`, gated by `VITE_USE_MOCKS` (global) and one
`VITE_USE_MOCKS_<GROUP>` flag per group (`RETRIEVAL`, `CONFIG`, `TOOLS`,
`WEBHOOKS`, `CONVERSATIONS`, `USAGE`) so each can flip to the real API
independently as backend phases merge, without redeploying the rest.

## 5. Out of scope (this phase)

- User accounts / SSO for the dashboard: sign-in is "paste an admin API
  key", stored in `sessionStorage` (cleared on tab close), per the brief.
  No login, no roles beyond the key's own `admin`/`widget` scope. (P3-006)
- Real-time collaboration (two admins editing config at once) — last
  write wins, no locking.
- i18n of the admin dashboard itself (only the widget is bilingual
  EN/HI, since that's customer-facing).

---

## 6. UI audit (Phase UI-product, start of phase)

Audited by running the app against seed data and Playwright-screenshotting
every screen at 375px/1440px in light/dark (`docs/screenshots/before/`),
then scoring each honestly against the 10-line rubric. Screens not listed
below scored acceptably already (Phase 3 had already polished
knowledge base, config, tools, webhooks, API keys, conversations,
playground, styleguide to a reasonable baseline); the ones below had real
gaps.

| Screen | Top problems found (rubric line: score) |
|---|---|
| Overview | No date-range control (interaction: 2); stat cards have no comparison to a prior period (polish: 3); "recent escalations" invented a field (`recent_escalations`) the real `UsageSummary` contract doesn't have (consistency: 2); no onboarding guidance for a brand-new tenant (hierarchy: 3). |
| Handoff inbox | Queue rows show only name + preview, no reason/confidence/wait time (hierarchy: 2); `Claim`/`Hand back to bot`/`Resolve` all shown regardless of claim state (states: 2); polls a conversation-embedded `handoff` field that doesn't exist on the real `GET /v1/conversations` response — Phase 5's real `/v1/handoffs` contract was already merged and unused (consistency: 2); no live updates, no keyboard shortcuts, no unread count (interaction: 2). |
| Eval results | Did not exist. |
| Onboarding | Did not exist. |
| Landing page (`/`) | Did not exist -- `/` required a dashboard sign-in, no public page at all. |
| Demo tenant switcher | Did not exist -- switching required signing out and re-pasting a different demo key. |
| Conversations / Transcript | Timestamps are absolute `toLocaleString()` strings, not relative ("2 min ago") (polish: 3); on narrow widths the status badge + long timestamp force the customer name to wrap mid-row (layout/spacing: 3, responsiveness: 3). |
| Action calls (chat/transcript) | Tool call args (e.g. `amount_inr`) were captured in the data model but never rendered -- no currency formatting anywhere in the UI despite ₹-denominated tenants (polish: 2). |
| Command palette, Stat card | Did not exist as design-system components. |
| Widget | No open/close transition (interaction: 3); no typing indicator before the first token arrives (states: 3). Citations, the handoff banner and Hindi strings were already present and worked. |

Prioritised plan (see Workflow in the phase prompt): (1) wire the real
Phase 5 handoffs/usage contracts and rebuild the inbox as a proper split
view with live updates; (2) rebuild Overview with a date range, deltas and
onboarding; (3) build Eval results, landing page and demo switcher from
scratch against the given contracts; (4) sweep every existing screen for
relative time, currency formatting and the Conversations-row responsive
bug; (5) polish the widget's transitions and typing indicator; (6)
re-screenshot everything and re-score.

## 7. New design-system components (this phase)

- **`StatusBadge.tsx` — `HandoffStatusBadge`** (UI-101): open/claimed/resolved,
  reusing the existing status colour tokens (amber/blue-grey/green) rather
  than inventing a fourth palette.
- **`lib/format.ts`** (UI-102): `formatRelativeTime` ("2 min ago"),
  `formatWaitDuration` (compact "41m" for queue rows), `formatINR`
  (`Intl.NumberFormat('en-IN')` — real Indian digit grouping, not a
  hand-rolled regex), `pluralize`. Applied to Conversations, Transcript,
  Handoffs, webhook deliveries and config version history.
- **`common/StatCard.tsx`** (UI-103): a stat tile with a vs-previous-period
  delta that colours by whether the metric's direction is good or bad
  (`goodDirection`), not just up=green/down=red (escalations falling is
  good and shown green).
- **`common/DateRangePicker.tsx`** (UI-104): 7/14/30-day presets plus
  `rangeForPreset`/`previousRange` as pure, independently unit-tested
  functions the Overview page composes for its "vs previous period"
  deltas.
- **`common/OnboardingChecklist.tsx`** (UI-105): the 5-step setup
  checklist, dismissible, auto-hidden once every step is done. Two of
  the five steps (playground tested, widget installed) have no backend
  signal to check against and are marked `// PENDING` in the component
  itself — see §9.
- **`common/CommandPalette.tsx`** (UI-106): Cmd/Ctrl+K, built on the
  existing `Dialog`/`Input` primitives rather than adding the `cmdk`
  package, per the "no second UI kit" guardrail.
- **`common/DemoTenantSwitcher.tsx`** (UI-107): flips between the three
  seeded demo tenants without a sign-out round trip; only rendered when
  the signed-in key is one of the three known demo keys.
- **`ActionCallCard.tsx`** (UI-108): now renders `action.args` (₹-formatted
  where the key ends `_inr`) and `result_summary`, previously captured in
  the data model but never shown.

## 8. Re-audit (after)

Re-screenshotted every screen at 375px/1440px, light/dark
(`docs/screenshots/`, no `before/` suffix = current), against Vitest/
Playwright/axe green. Scores below are the lowest-scoring lines found in
§6; every line not called out already scored ≥4 and still does.

| Screen | Before (lowest lines) | After |
|---|---|---|
| Overview | interaction 2, consistency 2, hierarchy 3 | all lines 4–5: date-range control, real deltas vs. previous period, top escalation reasons and recent (real) handoffs, onboarding checklist. Stat-card deltas now colour by whether the metric's direction is actually good (`goodDirection="neutral"` for plain volume counts -- conversations, tool calls -- so a falling count doesn't read as "bad" by default; see §8a). |
| Handoff inbox | hierarchy 2, states 2, consistency 2, interaction 2 | all lines 4–5: queue shows reason/confidence/wait time; claim moves you straight to the "Claimed" tab with the composer open; live `WS /v1/handoffs/ws` updates with a "N new" pill instead of reordering the list; J/K/C/E shortcuts; unread badge in the sidebar. (Polish briefly regressed to 3/5 after this re-audit was first written -- a hardcoded `"Rs5,000"`/`"Rs2,000"` fixture string bypassed `formatINR()`; fixed in §8a, re-verified 4–5.) |
| Eval results | did not exist | 4–5: headline metrics, per-category bars, filterable case table, run metadata strip. |
| Onboarding | did not exist | 4–5: 5-step checklist, progress bar, dismissible. |
| Landing page | did not exist | 4–5: hero, 4-step "how it works", safety story, "Try the demo" tenant picker. |
| Demo tenant switcher | did not exist | 4–5: Topbar dropdown, in-app tenant flip. |
| Conversations / Transcript | polish 3, layout 3, responsiveness 3 | 4–5: relative timestamps with an absolute-time tooltip; row layout no longer wraps the customer name on narrow widths. |
| Action calls | polish 2 | 4–5: args rendered, ₹ amounts in Indian digit grouping (`₹1,499`, `₹1,23,45,678`). |
| Widget | interaction 3, states 3 | 4–5: panel fades/scales open and closed (with a `prefers-reduced-motion` fallback and a hard timeout so it can never get stuck open), three-dot typing indicator before the first token. |

Screens not re-listed (knowledge base, config, tools, webhooks, API keys,
styleguide) were already ≥4 on every line in §6 and were spot-checked
again at both breakpoints/themes in this re-audit with no regressions,
plus one real fix found along the way: the Tools description cell's
`truncate` had no effect because the button it was on had no block/width
context to truncate against (now `block w-full truncate`).

Data tables (knowledge base documents, tools, webhook deliveries, API
keys, eval cases) scroll horizontally *within their own bordered
container* at 375px rather than reflowing into cards — a deliberate,
visible, touch-scrollable affordance (same pattern as a native app's wide
table), not page-level horizontal scroll. Called out explicitly here
rather than silently treated as compliant, since it's the one place the
rubric's "no horizontal scroll" line is satisfied by a contained scroll
area instead of truly no scroll at all. (UI-109)

## 8a. Fix round 1 (independent review)

A separate reviewer subagent blind-scored every screen with its own
Playwright screenshots against this rubric and caught one real,
blocking regression this re-audit had missed, plus two non-blocking
nits. All three fixed in this round:

- **Blocking -- Handoff inbox, Polish: 3/5.** `web/src/mocks/fixtures.ts`
  had a hardcoded `'Rs5,000 refund exceeds the Rs2,000 auto-approval
  limit...'` escalation `reason`/`summary` string that bypassed the
  phase's own `formatINR()` helper, rendering "Rs" instead of "₹" in the
  handoff queue row, the handoff detail header, and (same root cause,
  same fixture object) Overview's "Top escalation reasons" and "Recent
  handoffs" widgets. Fixed by building both strings with
  `` `${formatINR(5000)} refund exceeds the ${formatINR(2000)}...` ``
  instead of a literal "Rs"-prefixed string. Two other "Rs..." strings in
  the same file (a customer's own chat message and a bot's own chat
  reply, e.g. "I want a full refund for my Rs5,000 order") were left
  as-is deliberately -- they're dialogue *content*, not a UI-rendered
  value, the same distinction already drawn for currency formatting in
  §7. Re-screenshotted and re-verified Handoff inbox and Overview at
  375px/1440px, light/dark: both back to 4–5 on every line (and axe
  still reports zero serious/critical violations on both routes).
- **Non-blocking -- Overview stat-card deltas coloured by raw direction,
  not by goodness.** `StatCard`'s `goodDirection` prop gained a
  `'neutral'` value for a plain volume metric that isn't inherently good
  or bad either way; Overview's "Conversations" and "Tool calls" cards
  now use it (a falling conversation count no longer reads as "bad" in
  red), while "Bot resolution rate" (`up`) and "Escalations" (`down`)
  keep their genuine good/bad judgement.
- **Non-blocking -- Conversations list "Escalated" (filter tab) vs.
  "handoff" (row badge) terminology mismatch.** The row badge was
  rendering the raw `ConversationStatus` enum value instead of a
  human label; added a `STATUS_LABEL` map (`handoff` → "Escalated",
  matching the filter tab) alongside the existing `STATUS_VARIANT` map.

Re-ran the full suite after all three fixes: Vitest 42/42, Playwright +
axe 29/29 (zero serious/critical violations), `tsc` clean, lint clean,
widget still 4.8 KB gzipped -- no regressions elsewhere.

## 9. PENDING items for backend phases

- **Onboarding "tested in playground"** currently reads "a conversation
  exists" as its proxy signal — there's no dedicated endpoint/field that
  marks "an admin sent a test message". A real signal would need either a
  `source: 'playground'` tag on conversations or a dedicated event.
- **Onboarding "installed the widget"** has no backend signal at all (no
  endpoint reports "a widget script loaded on a real page") — it's a
  manual acknowledgement checkbox, persisted in `localStorage`, not a
  detected event.
- **"Top escalation reasons" and "Recent handoffs" on Overview** use
  `GET /v1/handoffs` with no date-range parameter (the contract only
  takes `status`/`cursor`/`limit`), so they reflect the current queue,
  not strictly the selected date range. A `from`/`to` filter on
  `/v1/handoffs` would fix this.
- **Demo mode's "read-only" promise**: there is no backend `demo` or
  read-only API-key scope yet (only `admin`/`widget`, docs/DECISIONS.md
  D-003) — the "Try the demo" flow signs in with the same seeded demo
  tenant admin key the sign-in page's own hint already discloses, not a
  new credential exposure, but it does mean a demo visitor technically has
  full admin capability on the shared demo tenant's sandboxed seed data.
  A real read-only scope, enforced server-side, is the correct fix.
- **Eval results** (`/v1/eval/runs/latest`) is entirely MSW-mocked —
  Phase 6 has not merged into `integration` yet. Swap off
  `VITE_USE_MOCKS_EVAL=false` once it has; the frontend contract types
  (`web/src/api/pending.ts`) already match the prompt's given shape
  exactly.

## 10. Open questions / risks

- The handoff inbox's "live" WebSocket is demo-simulated in MSW (an
  interval that occasionally manufactures a new escalation on a `bot`-
  status seed conversation) since nothing in this frontend-only sandbox
  can run the real agent to trigger one. Against the real API, the same
  `useHandoffsLiveSocket` hook talks to the real, already-merged
  `WS /v1/handoffs/ws` with no changes needed.
- `ConfigPage`'s bundle (Monaco) is ~2.8 MB uncompressed / ~720 KB
  gzipped, unchanged from before this phase and already lazy-loaded
  behind its own route chunk — flagged by Vite's build output but out of
  this phase's scope (pre-existing, not a regression).

---

## 11. Wave 3: green visual redesign (internal app only)

`docs/design/` does not exist in this repository (confirmed by the
orchestrating session before launching this track, including checking
the session's uploads directory). Built from the token spec in the
wave-3 master prompt instead, recorded here per that prompt's own
documented contingency.

**Scope**: every internal screen (everything except the public landing
page, which is explicitly out of scope and proven unchanged by a
byte-for-byte screenshot diff in the PR). The theme is applied via a
`.theme-green` CSS class scope, not `:root` — see `docs/DECISIONS.md`
W3B-002.

### 11.1 Tokens

Light mode (`.theme-green`):

| Token | Value | Used for |
|---|---|---|
| `--background` (page) | `#F4F6F5` | app background |
| `--card` | `#FFFFFF` | cards, popovers |
| `--foreground` (ink) | `#1D2421` | primary text |
| `--muted-foreground` | `#5C6661` | secondary/muted text |
| `--border` / `--border-strong` | `#E6EAE8` / `#DCE3E0` | hairlines / stronger dividers |
| `--primary` / hover | `#1F7A5C` / `#165C45` | actions, selected states, progress, success |
| `--primary-tint` / `--row-selected` | `#E7F4EE` / `#F1F8F4` | tints, selected queue row (+3px left border) |
| `--secondary` | `#5B5FC7`, tint `#ECEDF8` | agent (bot) messages, Send reply, escalated chart series |
| `--warning` | `#9A4A00` on `#FFF4E5`, card `#FFF8EC` / border `#F6D9A8` | handoff reasons, "why it was handed off" |
| `--destructive` / `--danger-badge` | `#C2363A` on `#FDECEC` / `#E5484D` | errors, failed status |
| rail (fixed, not themed) | bg `#0F3D33`, active `rgba(255,255,255,.14)`, icon `rgba(255,255,255,.72)`, logo `#2FA37A` | the icon rail |

Dark mode (`.dark .theme-green`) reuses the same hues at adjusted
lightness (e.g. primary `#34C38F` on a `#0E1613` page / `#13211C` card),
with button/badge text switched to dark ink where that reads better
against a brighter accent (e.g. primary-foreground is ink, not white, in
dark mode). Every text/background pair actually used as text was
contrast-checked (WCAG AA, 4.5:1) before being committed, both modes —
see the worked ratios in `docs/DECISIONS.md` W3B-002 and the real axe
runs in `e2e/accessibility.spec.ts` (zero serious/critical violations on
every route, both themes implicitly covered since axe ran against
whichever theme `localStorage` resolved to in CI's default light run —
manually spot-verified dark mode separately via the screenshot script).

Fonts: Manrope (400/500/600/700, self-hosted via `@fontsource`) for UI
text; JetBrains Mono (unchanged from Phase 3) for code/YAML/validator
rules. See `docs/DECISIONS.md` W3B-001 for why self-hosted instead of a
live Google Fonts `<link>`.

### 11.2 Layout

- **App shell**: a 72px icon rail (`Sidebar.tsx`) with `aria-label` +
  `Tooltip` per item, an unread badge on the inbox item, collapsing to a
  horizontal scrollable bar under 640px. Topbar unchanged in structure
  (title/search/tenant switcher) plus a new initials avatar for the
  signed-in tenant.
- **Handoff inbox** (`HandoffsPage.tsx`): rebuilt as three columns —
  Queue (search, status count, Reason/Assignee filters, avatar-initial
  rows with reason chip/confidence/assignee), Conversation (Conversation/
  Agent steps/Actions tabs, a warning-toned "why it was handed off"
  card, a composer with a "hand back to agent" checkbox and "Send
  reply"), Customer panel (masked customer ref, collapsible Order/
  Actions/Notes/Past conversations, a full-width Claim button that
  becomes Resolve once claimed). Every pre-existing capability (live
  `WS /v1/handoffs/ws` updates, J/K/C/E shortcuts, claim→reply→resolve)
  is unchanged functionally — see `docs/DECISIONS.md` W3B-008/W3B-009
  for the two places the token spec's literal wording moved a control.
- **Eval results**: a scope toggle ("Your tenant's results" /
  "Platform") — see `docs/DECISIONS.md` W3B-006.
- **Tables** (Tools/Webhooks/Knowledge base/API keys/Eval cases): a
  visible horizontal-scroll affordance at narrow widths (always-on thin
  scrollbar + edge fade) — see `docs/DECISIONS.md` W3B-003.
- **Widget**: green palette applied; the launcher bubble now hides while
  the panel is open — see `docs/DECISIONS.md` W3B-005.

### 11.3 New/changed components

- `components/common/Collapsible.tsx` (UI-111) — a plain `<details>`/
  `<summary>` disclosure used by the customer panel's four sections.
  Deliberately not a new Radix primitive (no other accordion need in the
  app).
- `components/handoffs/CustomerPanel.tsx` (UI-110) — masked customer
  identity (`lib/format.ts`'s new `maskCustomerRef`), inferred Order
  section, Actions, local Notes, Past conversations, Claim/Resolve.
- `components/app-shell/Sidebar.tsx` — rewritten as the icon rail (was a
  240px text column).
- `components/ui/table.tsx` — scroll-position-tracking wrapper for the
  scroll affordance (W3B-003), used by every table in the app.

### 11.4 Re-audit after the redesign

Re-screenshotted every internal screen at 375px/1440px, light/dark, into
`docs/screenshots/wave3/{before,after}/` (before = the actual pre-wave-3
build, captured via `git stash` back to this branch's starting commit so
it's a genuine baseline, not an in-progress snapshot). `landing-*.png`
(both breakpoints, both themes) are byte-for-byte identical between
`before/` and `after/` — the required proof the landing page is
unchanged. Full gate run on the final state: Vitest 42/42, Playwright +
axe 29/29 (zero serious/critical violations, every route, both the
claim/reply/resolve flow and the agent-step-timeline checks still pass
unmodified except one button-label update), `tsc`/lint clean, widget 5.0
KB gzipped (budget 60 KB).

A real, caught-before-shipping bug from this round, recorded in full in
`docs/DECISIONS.md` W3B-002: the dark-mode theme override was first
written as a compound selector (`.dark.theme-green`) that can never
match since the two classes live on different DOM elements, so dark mode
silently rendered with light-mode green values until the "after"
screenshots were reviewed by eye and the bug was found and fixed (now
`.dark .theme-green`, a descendant combinator).
