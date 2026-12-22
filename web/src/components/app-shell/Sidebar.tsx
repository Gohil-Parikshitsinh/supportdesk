import {
  BookOpenIcon,
  FileCodeIcon,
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

import { cn } from '@/lib/utils'

const NAV_ITEMS = [
  { to: '/', label: 'Overview', icon: LayoutDashboardIcon, end: true },
  { to: '/knowledge-base', label: 'Knowledge base', icon: BookOpenIcon },
  { to: '/config', label: 'Agent config', icon: FileCodeIcon },
  { to: '/tools', label: 'Tools', icon: WrenchIcon },
  { to: '/webhooks', label: 'Webhooks', icon: WebhookIcon },
  { to: '/api-keys', label: 'API keys', icon: KeyIcon },
  { to: '/conversations', label: 'Conversations', icon: MessagesSquareIcon },
  { to: '/handoffs', label: 'Handoff inbox', icon: HeadsetIcon },
  { to: '/playground', label: 'Chat playground', icon: SquareTerminalIcon },
] as const

export function Sidebar() {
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
              {item.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}
