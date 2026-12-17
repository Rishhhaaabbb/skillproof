'use client'

import {
  CheckCircle2, XCircle, Lightbulb,
  AlertTriangle, ChevronDown, ChevronUp,
} from 'lucide-react'
import { useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Types — exact shape returned by jd_analyzer.py
// ---------------------------------------------------------------------------
interface MatchedRequirement {
  requirement: string
  evidence_citation?: string
  evidence?: string   // older shape fallback
}

interface GapAnalysisData {
  matched_requirements?: Array<string | MatchedRequirement>
  missing_requirements?: string[]
  recommended_actions?: string[]
  readiness_estimate?: number
  citation_hallucination_rate?: number
}

interface GapAnalysisPanelProps {
  // Accept either the top-level gap object (from target-roles page)
  // or legacy props named gapAnalysis (kept for backward compat)
  gap?: GapAnalysisData
  gapAnalysis?: GapAnalysisData
  className?: string
}

// ---------------------------------------------------------------------------
// Helper: normalise a matched requirement (string or object)
// ---------------------------------------------------------------------------
function parseMatched(item: string | MatchedRequirement): {
  requirement: string
  citation: string | undefined
} {
  if (typeof item === 'string') return { requirement: item, citation: undefined }
  return {
    requirement: item.requirement,
    citation: item.evidence_citation ?? item.evidence,
  }
}

// ---------------------------------------------------------------------------
// Readiness bar colours
// ---------------------------------------------------------------------------
function readinessColor(score: number) {
  if (score >= 75) return 'text-emerald-600 dark:text-emerald-400'
  if (score >= 50) return 'text-amber-600 dark:text-amber-400'
  return 'text-red-600 dark:text-red-400'
}
function readinessBarColor(score: number) {
  if (score >= 75) return '[&_[data-slot=progress-indicator]]:bg-emerald-500'
  if (score >= 50) return '[&_[data-slot=progress-indicator]]:bg-amber-500'
  return '[&_[data-slot=progress-indicator]]:bg-red-500'
}

// ---------------------------------------------------------------------------
// Collapsible recommended actions
// ---------------------------------------------------------------------------
function RecommendedActions({ actions }: { actions: string[] }) {
  const [open, setOpen] = useState(false)
  if (actions.length === 0) return null

  return (
    <div className="rounded-xl border border-border/60 bg-card p-4">
      <button
        type="button"
        onClick={() => setOpen(v => !v)}
        className="flex w-full items-center gap-2 text-left"
      >
        <Lightbulb className="h-4 w-4 text-amber-500" />
        <span className="flex-1 text-sm font-semibold">
          Recommended Actions
        </span>
        <Badge variant="secondary" className="text-xs">{actions.length}</Badge>
        {open
          ? <ChevronUp className="h-4 w-4 text-muted-foreground" />
          : <ChevronDown className="h-4 w-4 text-muted-foreground" />
        }
      </button>

      {open && (
        <ol className="mt-4 flex flex-col gap-2.5">
          {actions.map((action, i) => (
            <li key={i} className="flex items-start gap-3">
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-bold text-primary">
                {i + 1}
              </span>
              <span className="text-sm leading-relaxed">{action}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------
export default function GapAnalysisPanel({
  gap,
  gapAnalysis,
  className,
}: GapAnalysisPanelProps) {
  // Accept either prop name
  const data = gap ?? gapAnalysis

  if (!data) {
    return (
      <div className={cn(
        'flex flex-col items-center gap-3 rounded-xl border border-dashed border-border py-12 text-center',
        className,
      )}>
        <XCircle className="h-8 w-8 text-muted-foreground/30" />
        <p className="text-sm text-muted-foreground">No gap analysis data.</p>
      </div>
    )
  }

  const matched = data.matched_requirements ?? []
  const missing = data.missing_requirements ?? []
  const actions = data.recommended_actions ?? []
  const readiness = data.readiness_estimate ?? null
  const hallucinationRate = data.citation_hallucination_rate ?? 0

  return (
    <div className={cn('flex flex-col gap-4', className)}>
      {/* Readiness estimate bar */}
      {readiness !== null && (
        <div className="flex flex-col gap-2 rounded-xl border border-border/60 bg-card p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
              Readiness Estimate
            </span>
            <span className={cn('text-lg font-bold tabular-nums', readinessColor(readiness))}>
              {Math.round(readiness)}%
            </span>
          </div>
          <Progress
            value={readiness}
            className={cn('h-2.5', readinessBarColor(readiness))}
          />
          <p className="text-xs text-muted-foreground">
            {readiness >= 75
              ? 'Strong match — you meet most requirements.'
              : readiness >= 50
              ? 'Solid foundation — close a few gaps to stand out.'
              : readiness >= 30
              ? 'Moderate match — several key requirements need work.'
              : 'Significant gaps — work through the tasks below.'}
          </p>
        </div>
      )}

      {/* Hallucination warning */}
      {hallucinationRate > 0 && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/8 px-4 py-3 text-xs text-amber-700 dark:text-amber-400">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            {Math.round(hallucinationRate * 100)}% of citations could not be verified against
            your repos and were moved to missing requirements.
          </span>
        </div>
      )}

      {/* Matched / Missing grid */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Matched */}
        <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/5 p-5">
          <div className="mb-4 flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
            <p className="text-sm font-semibold text-emerald-700 dark:text-emerald-400 flex-1">
              Matched Requirements
            </p>
            <Badge variant="secondary" className="text-xs">{matched.length}</Badge>
          </div>

          {matched.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              No requirements matched yet.
            </p>
          ) : (
            <ul className="flex flex-col gap-3">
              {matched.map((item, i) => {
                const { requirement, citation } = parseMatched(item)
                return (
                  <li key={i} className="flex flex-col gap-1">
                    <div className="flex items-start gap-2">
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />
                      <span className="text-sm">{requirement}</span>
                    </div>
                    {citation && (
                      <div className="ml-5.5">
                        <Badge
                          variant="outline"
                          className="border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 font-mono text-[10px]"
                        >
                          {citation}
                        </Badge>
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </div>

        {/* Missing */}
        <div className="rounded-xl border border-red-500/20 bg-red-500/5 p-5">
          <div className="mb-4 flex items-center gap-2">
            <XCircle className="h-4 w-4 text-red-500" />
            <p className="text-sm font-semibold text-red-700 dark:text-red-400 flex-1">
              Missing Requirements
            </p>
            <Badge variant="secondary" className="text-xs">{missing.length}</Badge>
          </div>

          {missing.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              You meet all identified requirements.
            </p>
          ) : (
            <ul className="flex flex-col gap-2">
              {missing.map((req, i) => (
                <li key={i} className="flex items-start gap-2">
                  <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-500" />
                  <span className="text-sm">{req}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* Recommended actions */}
      <RecommendedActions actions={actions} />
    </div>
  )
}
