'use client'

import {
  GitBranch, Clock, CheckCheck, Ban,
  ExternalLink, Code2, Tag, CalendarCheck2,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Types — matches Task shape from backend routers/target_roles.py
// ---------------------------------------------------------------------------
interface VerificationSignal {
  file_pattern?: string
  keyword?: string
  repo?: string
  [key: string]: unknown
}

interface TaskData {
  id: number
  missing_requirement: string
  target_repo?: string
  task_description: string
  verification_signal?: VerificationSignal | Record<string, unknown>
  status: 'assigned' | 'verified_complete' | 'expired'
  created_at: string
  verified_at?: string
}

interface TaskCardProps {
  task: TaskData
  onComplete?: (taskId: number) => void
  className?: string
}

// ---------------------------------------------------------------------------
// Status config
// ---------------------------------------------------------------------------
const STATUS = {
  assigned: {
    label: 'Assigned',
    icon: Clock,
    className:
      'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-400',
  },
  verified_complete: {
    label: 'Verified Complete',
    icon: CheckCheck,
    className:
      'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
  },
  expired: {
    label: 'Expired',
    icon: Ban,
    className: 'border-border bg-muted/50 text-muted-foreground',
  },
}

// ---------------------------------------------------------------------------
// Verification signal display
// ---------------------------------------------------------------------------
function SignalBadge({ label, value }: { label: string; value: string }) {
  if (!value) return null
  return (
    <span className="flex items-center gap-1.5 rounded-md border border-border/60 bg-muted/40 px-2 py-1">
      <Code2 className="h-3 w-3 text-muted-foreground shrink-0" />
      <span className="text-[10px] font-medium text-muted-foreground uppercase tracking-wide">
        {label}
      </span>
      <code className="text-xs font-mono text-foreground/80">{value}</code>
    </span>
  )
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------
export default function TaskCard({ task, onComplete, className }: TaskCardProps) {
  const cfg = STATUS[task.status]
  const StatusIcon = cfg.icon

  const signal = task.verification_signal as VerificationSignal | undefined
  const filePattern = signal?.file_pattern
  const keyword = signal?.keyword
  const signalRepo = signal?.repo

  // Build GitHub link for target_repo if it looks like a bare repo name
  const repoDisplay = task.target_repo
  const isNewRepo = repoDisplay === 'new-repo'

  return (
    <div
      className={cn(
        'flex flex-col gap-3 rounded-xl border border-border/60 bg-card p-5',
        task.status === 'expired' && 'opacity-60',
        className,
      )}
    >
      {/* Header: requirement label + status badge */}
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <Tag className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground truncate">
            {task.missing_requirement}
          </p>
        </div>

        <span
          className={cn(
            'flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium',
            cfg.className,
          )}
        >
          <StatusIcon className="h-3 w-3" />
          {cfg.label}
        </span>
      </div>

      {/* Task description */}
      <p className="text-sm leading-relaxed">{task.task_description}</p>

      {/* Target repo */}
      {repoDisplay && !isNewRepo && (
        <div className="flex items-center gap-1.5">
          <GitBranch className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
          <a
            href={`https://github.com/${repoDisplay}`}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-1 text-xs text-primary hover:underline font-mono"
            onClick={e => e.stopPropagation()}
          >
            {repoDisplay}
            <ExternalLink className="h-3 w-3 opacity-60" />
          </a>
        </div>
      )}
      {isNewRepo && (
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <GitBranch className="h-3.5 w-3.5 shrink-0" />
          <span>Create a new repository for this task</span>
        </div>
      )}

      {/* Verification signal */}
      {(filePattern || keyword) && (
        <div className="flex flex-col gap-1.5">
          <p className="text-xs font-medium text-muted-foreground">
            Verification — push a commit that satisfies:
          </p>
          <div className="flex flex-wrap gap-2">
            {filePattern && filePattern !== '*' && (
              <SignalBadge label="file pattern" value={filePattern} />
            )}
            {keyword && (
              <SignalBadge label="commit keyword" value={keyword} />
            )}
            {signalRepo && signalRepo !== repoDisplay && signalRepo !== 'new-repo' && (
              <SignalBadge label="repo" value={signalRepo} />
            )}
          </div>
          <p className="text-[10px] text-muted-foreground/70">
            Verification is automatic — push the right commits and re-run analysis.
          </p>
        </div>
      )}

      {/* Verified at timestamp */}
      {task.status === 'verified_complete' && task.verified_at && (
        <div className="flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-400">
          <CalendarCheck2 className="h-3.5 w-3.5 shrink-0" />
          Verified on{' '}
          {new Date(task.verified_at).toLocaleDateString('en-US', {
            month: 'long', day: 'numeric', year: 'numeric',
          })}
        </div>
      )}

      {/* Assigned date */}
      {task.status === 'assigned' && (
        <p className="text-[10px] text-muted-foreground/60">
          Assigned{' '}
          {new Date(task.created_at).toLocaleDateString('en-US', {
            month: 'short', day: 'numeric', year: 'numeric',
          })}
          {' · '}expires 21 days after assignment
        </p>
      )}
    </div>
  )
}
