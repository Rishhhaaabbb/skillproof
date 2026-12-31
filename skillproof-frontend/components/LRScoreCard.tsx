'use client'

import { useEffect, useState } from 'react'
import { TrendingUp, Info, ChevronDown, ChevronUp } from 'lucide-react'
import { cn } from '@/lib/utils'
import api from '@/lib/api'

interface FeatureImportance {
  feature: string
  importance: number
}

interface LRScoreCardProps {
  lrScore?: number | null
  confidenceLevel?: string
  isLoading?: boolean
}

// Map raw feature names to human-readable labels
const FEATURE_LABELS: Record<string, string> = {
  total_reviews_given_365d: 'Code reviews given',
  total_reviews_given_90d:  'Recent code reviews',
  total_commits_365d:       'All-time commits',
  avg_commits_per_active_day: 'Commit intensity',
  pct_commits_with_body:    'Descriptive commits',
  weeks_with_activity_52w:  'Active weeks / year',
  pct_weeks_active_52w:     'Week activity rate',
  active_days_365d:         'Active coding days',
  longest_commit_streak_days: 'Longest streak',
  pct_repos_with_topics:    'Documented repos',
  review_to_pr_ratio:       'Review/PR ratio',
  avg_commit_message_length: 'Message quality',
  distinct_languages_count: 'Language breadth',
}

function friendlyName(raw: string): string {
  return FEATURE_LABELS[raw] ?? raw.replace(/_/g, ' ')
}

function tierFromScore(score: number): { label: string; color: string; barColor: string } {
  if (score >= 65) return {
    label: 'Strong',
    color: 'text-emerald-600 dark:text-emerald-400',
    barColor: 'bg-emerald-500',
  }
  if (score >= 35) return {
    label: 'Developing',
    color: 'text-amber-600 dark:text-amber-400',
    barColor: 'bg-amber-500',
  }
  return {
    label: 'Early Stage',
    color: 'text-blue-600 dark:text-blue-400',
    barColor: 'bg-blue-500',
  }
}

export default function LRScoreCard({
  lrScore,
  confidenceLevel,
  isLoading,
}: LRScoreCardProps) {
  const [importances, setImportances] = useState<FeatureImportance[]>([])
  const [showDetails, setShowDetails] = useState(false)
  const [loadingImportances, setLoadingImportances] = useState(false)

  const score = lrScore ?? null
  const hasScore = score !== null && score !== undefined

  // Fetch importances lazily when user opens the detail panel
  useEffect(() => {
    if (!showDetails || importances.length > 0) return
    setLoadingImportances(true)
    api.get<{ importances: FeatureImportance[] }>('/api/analysis/feature-importances')
      .then(d => setImportances(d.importances.slice(0, 8)))
      .catch(() => {})
      .finally(() => setLoadingImportances(false))
  }, [showDetails, importances.length])

  if (isLoading) {
    return (
      <div className="flex flex-col gap-3 rounded-xl border border-border/60 bg-card p-5">
        <div className="h-4 w-28 animate-pulse rounded bg-muted" />
        <div className="h-8 w-16 animate-pulse rounded bg-muted" />
        <div className="h-3 w-20 animate-pulse rounded bg-muted" />
      </div>
    )
  }

  const tier = hasScore ? tierFromScore(score) : null

  return (
    <div className="flex flex-col gap-2 rounded-xl border border-border/60 bg-card p-5">
      {/* Header */}
      <div className="flex items-center justify-between gap-1">
        <div className="flex items-center gap-1.5">
          <TrendingUp className="h-3.5 w-3.5 text-muted-foreground" />
          <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
            ML Readiness
          </p>
        </div>
        {hasScore && (
          <button
            type="button"
            onClick={() => setShowDetails(v => !v)}
            className="flex items-center gap-0.5 text-[10px] text-muted-foreground hover:text-foreground transition-colors"
            title="Show what drives this score"
          >
            <Info className="h-3 w-3" />
            {showDetails
              ? <ChevronUp className="h-3 w-3" />
              : <ChevronDown className="h-3 w-3" />
            }
          </button>
        )}
      </div>

      {/* Score */}
      <div className="flex items-end gap-1.5">
        <p className="text-3xl font-bold tabular-nums">
          {hasScore ? (
            <span className={tier?.color}>{Math.round(score)}</span>
          ) : (
            <span className="text-muted-foreground">—</span>
          )}
        </p>
        {hasScore && (
          <span className="mb-1 text-lg font-normal text-muted-foreground">/100</span>
        )}
      </div>

      {/* Tier label */}
      {hasScore && tier ? (
        <div className="flex items-center gap-2">
          <div className={cn('h-1.5 w-1.5 rounded-full', tier.barColor)} />
          <p className={cn('text-xs font-medium', tier.color)}>{tier.label}</p>
          {confidenceLevel && (
            <p className="text-xs text-muted-foreground">· {confidenceLevel} conf.</p>
          )}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">
          {hasScore ? '' : 'Model trained — run analysis to score'}
        </p>
      )}

      {/* What drives the score — lazy loaded */}
      {showDetails && (
        <div className="mt-2 border-t border-border/60 pt-3">
          <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
            Top signals this model uses
          </p>
          {loadingImportances ? (
            <div className="flex flex-col gap-1.5">
              {[1,2,3,4].map(i => (
                <div key={i} className="h-3 animate-pulse rounded bg-muted" />
              ))}
            </div>
          ) : importances.length === 0 ? (
            <p className="text-xs text-muted-foreground">Could not load importances.</p>
          ) : (
            <ul className="flex flex-col gap-1.5">
              {importances.map(f => {
                const pct = Math.min(100, Math.abs(f.importance) / 0.65 * 100)
                const positive = f.importance >= 0
                return (
                  <li key={f.feature} className="flex flex-col gap-0.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] text-foreground/70">
                        {friendlyName(f.feature)}
                      </span>
                      <span className={cn(
                        'text-[10px] font-mono tabular-nums',
                        positive ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-500',
                      )}>
                        {positive ? '+' : ''}{f.importance.toFixed(2)}
                      </span>
                    </div>
                    <div className="h-1 w-full overflow-hidden rounded-full bg-muted">
                      <div
                        className={cn('h-full rounded-full', positive ? 'bg-emerald-500' : 'bg-red-400')}
                        style={{ width: `${pct}%`, transition: 'width 0.4s ease' }}
                      />
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
