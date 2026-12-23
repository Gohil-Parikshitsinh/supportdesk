import * as React from 'react'
import { BrowserRouter, Outlet, Route, Routes } from 'react-router-dom'

import { AppShell } from '@/components/app-shell/AppShell'
import { LandingPage } from '@/pages/LandingPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { SignInPage } from '@/pages/SignInPage'

/** Wave 3 (W3B-002): every internal screen gets the new green visual
 * style -- the public landing page keeps its original design and is
 * rendered outside this wrapper (see docs/DESIGN.md "Wave 3"). Scopes
 * the `.theme-green` CSS-variable override (index.css) around the
 * whole subtree; `display: contents` so it adds no box of its own to
 * the layout.
 *
 * Wave 3 fix round 1 (W3B-010): the wrapper `<div>` alone is not
 * enough. Radix's `Dialog`/`Select`/`DropdownMenu`/`Tooltip` all render
 * their open content through a `Portal` straight to `document.body` --
 * a DOM-tree *sibling* of this wrapper, not a descendant, since CSS
 * custom-property inheritance follows the real DOM tree, not the React
 * tree. Every portaled dialog/select/dropdown-menu was silently falling
 * back to the un-scoped `:root` (indigo) tokens, caught by an
 * independent reviewer on the API-keys "Create key" dialog and the
 * handoff inbox's Reason/Assignee selects. Fixed by also toggling the
 * `theme-green` class on `document.body` itself for as long as this
 * layout is mounted: `document.body` is an ancestor of every Portal's
 * container (they append directly to it), so this one change fixes
 * every current and future Radix portal at once instead of threading a
 * `container` prop through each individual `Dialog.Portal`/
 * `Select.Portal`/`DropdownMenu.Portal`/`Tooltip.Portal` usage. */
function GreenThemeLayout() {
  React.useEffect(() => {
    document.body.classList.add('theme-green')
    return () => {
      document.body.classList.remove('theme-green')
    }
  }, [])

  return (
    <div className="theme-green contents">
      <Outlet />
    </div>
  )
}

// Route-level code splitting: Monaco (ConfigPage) and recharts
// (OverviewPage) are the two heaviest dependencies in the dashboard
// bundle -- lazy-loading every page keeps the initial sign-in/shell
// bundle small regardless of which screen a tenant lands on first.
const OverviewPage = React.lazy(() => import('@/pages/OverviewPage').then((m) => ({ default: m.OverviewPage })))
const EvalPage = React.lazy(() => import('@/pages/EvalPage').then((m) => ({ default: m.EvalPage })))
const KnowledgeBasePage = React.lazy(() => import('@/pages/KnowledgeBasePage').then((m) => ({ default: m.KnowledgeBasePage })))
const ConfigPage = React.lazy(() => import('@/pages/ConfigPage').then((m) => ({ default: m.ConfigPage })))
const ToolsPage = React.lazy(() => import('@/pages/ToolsPage').then((m) => ({ default: m.ToolsPage })))
const WebhooksPage = React.lazy(() => import('@/pages/WebhooksPage').then((m) => ({ default: m.WebhooksPage })))
const ApiKeysPage = React.lazy(() => import('@/pages/ApiKeysPage').then((m) => ({ default: m.ApiKeysPage })))
const ConversationsPage = React.lazy(() => import('@/pages/ConversationsPage').then((m) => ({ default: m.ConversationsPage })))
const ConversationDetailPage = React.lazy(() =>
  import('@/pages/ConversationDetailPage').then((m) => ({ default: m.ConversationDetailPage })),
)
const HandoffsPage = React.lazy(() => import('@/pages/HandoffsPage').then((m) => ({ default: m.HandoffsPage })))
const PlaygroundPage = React.lazy(() => import('@/pages/PlaygroundPage').then((m) => ({ default: m.PlaygroundPage })))
const StyleguidePage = React.lazy(() => import('@/pages/StyleguidePage').then((m) => ({ default: m.StyleguidePage })))

function PageFallback() {
  return <div className="text-muted-foreground p-6 text-sm">Loading...</div>
}

export function App() {
  return (
    <BrowserRouter>
      <React.Suspense fallback={<PageFallback />}>
        <Routes>
          <Route path="/" element={<LandingPage />} />

          <Route element={<GreenThemeLayout />}>
            <Route path="/sign-in" element={<SignInPage />} />
            <Route path="/styleguide" element={<StyleguidePage />} />

            <Route element={<AppShell />}>
              <Route path="/overview" element={<OverviewPage />} />
              <Route path="/knowledge-base" element={<KnowledgeBasePage />} />
              <Route path="/config" element={<ConfigPage />} />
              <Route path="/tools" element={<ToolsPage />} />
              <Route path="/webhooks" element={<WebhooksPage />} />
              <Route path="/api-keys" element={<ApiKeysPage />} />
              <Route path="/conversations" element={<ConversationsPage />} />
              <Route path="/conversations/:id" element={<ConversationDetailPage />} />
              <Route path="/handoffs" element={<HandoffsPage />} />
              <Route path="/eval" element={<EvalPage />} />
              <Route path="/playground" element={<PlaygroundPage />} />
            </Route>

            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </React.Suspense>
    </BrowserRouter>
  )
}
