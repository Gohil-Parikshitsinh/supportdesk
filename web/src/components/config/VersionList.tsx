import { CheckCircle2Icon, HistoryIcon } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { formatRelativeTime } from '@/lib/format'

import type { ConfigVersion } from '@/api/pending'

interface VersionListProps {
  versions: ConfigVersion[]
  activeVersion: number | undefined
  onView: (version: ConfigVersion) => void
  onActivate: (version: ConfigVersion) => void
}

export function VersionList({ versions, activeVersion, onView, onActivate }: VersionListProps) {
  return (
    <ol className="flex flex-col divide-y">
      {versions.map((version) => {
        const isActive = version.version === activeVersion
        return (
          <li key={version.version} className="flex items-center justify-between gap-3 py-3">
            <div className="min-w-0">
              <div className="flex items-center gap-2 text-sm font-medium">
                <HistoryIcon className="text-muted-foreground size-3.5" aria-hidden="true" />v{version.version}
                {isActive && (
                  <Badge variant="success">
                    <CheckCircle2Icon className="size-3" /> active
                  </Badge>
                )}
              </div>
              <p className="text-muted-foreground truncate text-xs">{version.note ?? 'No note'}</p>
              <p className="text-muted-foreground text-xs" title={new Date(version.created_at).toLocaleString()}>
                {formatRelativeTime(version.created_at)}
              </p>
            </div>
            <div className="flex shrink-0 gap-1.5">
              <Button variant="outline" size="sm" onClick={() => onView(version)}>
                View diff
              </Button>
              {!isActive && (
                <Button size="sm" onClick={() => onActivate(version)}>
                  Activate
                </Button>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}
