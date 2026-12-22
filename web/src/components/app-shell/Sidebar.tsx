import {
  BookOpenIcon,
  FileCodeIcon,
  FlaskConicalIcon,
  GaugeIcon,
  HeadsetIcon,
  KeyIcon,
  LayoutDashboardIcon,
  MessagesSquareIcon,
  SquareTerminalIcon,
  WebhookIcon,
  WrenchIcon,
} from 'lucide-react'
import { NavLink } from 'react-router-dom'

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

export function Sidebar() {
  const openHandoffs = useHandoffQueue('open')
  const unreadCount = openHandoffs.data?.length ?? 0

  return (
    <nav aria-label="Primary" className="bg-background flex h-full w-60 shrink-0 flex-col gap-1 border-r p-3">
      <div className="flex items-center gap-2 px-2 py-3">
        <GaugeIcon className="text-primary size-5" aria-hidden="true" />
        <span className="font-semibold tracking-tight">SupportDesk</span>
      </div>
      <ul className="flex flex-col gap-0.5">
        {NAV_ITEMS.map((item) => (
          <li key={item.to}>
            <NavLink
              to={item.to}
              end={'end' in item ? item.end : undefined}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-accent text-accent-foreground'
                    : 'text-muted-foreground hover:bg-accent/60 hover:text-foreground',
                )
              }
            >
              <item.icon className="size-4 shrink-0" aria-hidden="true" />
              <span className="flex-1">{item.label}</span>
              {'showUnread' in item && item.showUnread && unreadCount > 0 && (
                <span
                  className="bg-primary text-primary-foreground inline-flex min-w-5 items-center justify-center rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums"
                  aria-label={`${unreadCount} waiting`}
                >
                  {unreadCount}
                </span>
              )}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}
