import {
  BookOpenIcon,
  FileCodeIcon,
  FlaskConicalIcon,
  HeadsetIcon,
  KeyIcon,
  LayoutDashboardIcon,
  MessagesSquareIcon,
  SparkleIcon,
  SquareTerminalIcon,
  WebhookIcon,
  WrenchIcon,
} from 'lucide-react'
import { NavLink } from 'react-router-dom'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useHandoffQueue } from '@/hooks/useHandoffs'
import { cn } from '@/lib/utils'

export const NAV_ITEMS = [
  { to: '/overview', label: 'Overview', icon: LayoutDashboardIcon, end: true },
  { to: '/knowledge-base', label: 'Knowledge base', icon: BookOpenIcon },
  { to: '/config', label: 'Agent config', icon: FileCodeIcon },
  { to: '/tools', label: 'Tools', icon: WrenchIcon },
  { to: '/webhooks', label: 'Webhooks', icon: WebhookIcon },
  { to: '/api-keys', label: 'API keys', icon: KeyIcon },
  { to: '/conversations', label: 'Conversations', icon: MessagesSquareIcon },
  { to: '/handoffs', label: 'Handoff inbox', icon: HeadsetIcon, showUnread: true },
  { to: '/eval', label: 'Eval results', icon: FlaskConicalIcon },
  { to: '/playground', label: 'Chat playground', icon: SquareTerminalIcon },
] as const

/** Wave 3 (W3B-004): the app shell's navigation is now a 72px icon rail
 * (token spec: rail `#0F3D33`, active item `rgba(255,255,255,.14)`,
 * icons `rgba(255,255,255,.72)`) with a tooltip + `aria-label` per item
 * instead of the previous always-visible text label, and collapses to a
 * horizontal bar under 640px (same items, row layout, scrollable) rather
 * than the old off-canvas drawer -- replacing both the desktop and
 * mobile nav previously handled by `AppShell`'s own drawer state. */
export function Sidebar() {
  const openHandoffs = useHandoffQueue('open')
  const unreadCount = openHandoffs.data?.length ?? 0

  return (
    <nav
      aria-label="Primary"
      className="bg-rail-bg flex h-14 w-full shrink-0 items-center gap-1 overflow-x-auto px-2 sm:h-auto sm:w-18 sm:flex-col sm:gap-2 sm:overflow-visible sm:px-0 sm:py-3"
    >
      <div className="hidden shrink-0 items-center justify-center py-1 sm:flex">
        <span
          className="bg-rail-logo flex size-8 items-center justify-center rounded-lg text-white"
          aria-hidden="true"
        >
          <SparkleIcon className="size-4.5" />
        </span>
        <span className="sr-only">SupportDesk</span>
      </div>
      <ul className="flex shrink-0 items-center gap-1 sm:w-full sm:flex-col sm:gap-1.5">
        {NAV_ITEMS.map((item) => (
          <li key={item.to} className="shrink-0 sm:w-full sm:px-2">
            <Tooltip>
              <TooltipTrigger asChild>
                <NavLink
                  to={item.to}
                  end={'end' in item ? item.end : undefined}
                  aria-label={item.label}
                  className={({ isActive }) =>
                    cn(
                      'relative flex size-11 items-center justify-center rounded-lg transition-colors sm:mx-auto',
                      isActive
                        ? 'bg-rail-active text-rail-icon-active'
                        : 'text-rail-icon hover:bg-rail-active/60 hover:text-rail-icon-active',
                    )
                  }
                >
                  <item.icon className="size-5" aria-hidden="true" />
                  {'showUnread' in item && item.showUnread && unreadCount > 0 && (
                    <span
                      className="bg-danger-badge absolute top-1 right-1.5 inline-flex min-w-4 items-center justify-center rounded-full px-1 py-0.5 text-[9px] leading-none font-semibold text-white tabular-nums"
                      aria-label={`${unreadCount} waiting`}
                    >
                      {unreadCount}
                    </span>
                  )}
                </NavLink>
              </TooltipTrigger>
              <TooltipContent side="right">{item.label}</TooltipContent>
            </Tooltip>
          </li>
        ))}
      </ul>
    </nav>
  )
}
