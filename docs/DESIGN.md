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
