'use client'

import { useState } from 'react'
import {
  ShieldAlert, ShieldCheck, Scale,
  ChevronDown, ChevronUp,
  CheckCircle2, XCircle,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Types — matches EvaluationVerdict shape from the backend
// ---------------------------------------------------------------------------
interface VerdictData {
  skeptic_case?: string
  advocate_case?: string
  final_verdict?: string
  confidence?: number
  surviving_skeptic_points?: string[]
  surviving_advocate_points?: string[]
  created_at?: string
}

interface VerdictPanelProps {
  verdict?: VerdictData
  loading?: boolean
}

// ---------------------------------------------------------------------------
// Collapsible case card
// ---------------------------------------------------------------------------
interface CaseCardProps {
  title: string
  body: string
  points: string[]
  pointsLabel: string
  icon: React.ReactNode
  titleColor: string
  borderColor: string
  bgColor: string
  pointsColor: string
  pointIcon: React.ReactNode
}

function CaseCard({
  title, body, points, pointsLabel,
  icon, titleColor, borderColor, bgColor, pointsColor, pointIcon,
}: CaseCardProps) {
  const [expanded, setExpanded] = useState(true)

  return (
    <div className={cn('flex flex-col rounded-xl border p-5', borderColor, bgColor)}>
      {/* Header — always visible, clicking toggles body */}
      <button
        type="button"
        onClick={() => setExpanded(v => !v)}
        className="flex w-full items-center gap-2 text-left"
      >
        {icon}
        <span className={cn('text-sm font-semibold flex-1', titleColor)}>{title}</span>
        {expanded
          ? <ChevronUp className="h-4 w-4 text-muted-foreground" />
          : <ChevronDown className="h-4 w-4 text-muted-foreground" />
        }
      </button>

      {expanded && (
        <div className="mt-3 flex flex-col gap-3">
          {/* Case body */}
          {body ? (
            <p className="text-sm leading-relaxed text-foreground/80">{body}</p>
          ) : (
            <p className="text-sm text-muted-foreground italic">No case provided.</p>
          )}

          {/* Surviving points */}
          {points && points.length > 0 && (
            <div>
              <p className={cn(
                'mb-2 text-xs font-semibold uppercase tracking-wider',
                pointsColor,
              )}>
                {pointsLabel}
              </p>
              <ul className="flex flex-col gap-1.5">
                {points.map((pt, i) => (
                  <li key={i} className="flex items-start gap-2 text-xs text-foreground/70">
                    {pointIcon}
                    <span>{pt}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Confidence meter
// ---------------------------------------------------------------------------
function ConfidenceMeter({ confidence }: { confidence: number }) {
  // confidence comes in as 0-100 from the backend
  const pct = Math.min(100, Math.max(0, confidence))
  const color =
    pct >= 70 ? 'text-emerald-600 dark:text-emerald-400'
    : pct >= 40 ? 'text-amber-600 dark:text-amber-400'
    : 'text-red-600 dark:text-red-400'
  const barColor =
    pct >= 70 ? '[&_[data-slot=progress-indicator]]:bg-emerald-500'
    : pct >= 40 ? '[&_[data-slot=progress-indicator]]:bg-amber-500'
    : '[&_[data-slot=progress-indicator]]:bg-red-500'
  const label =
    pct >= 70 ? 'High confidence'
    : pct >= 40 ? 'Moderate confidence'
    : 'Low confidence'

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
          Panel Confidence
        </span>
        <span className={cn('text-sm font-bold tabular-nums', color)}>
          {Math.round(pct)}%
        </span>
      </div>
      <Progress
        value={pct}
        className={cn('h-2', barColor)}
      />
      <span className={cn('text-xs', color)}>{label}</span>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------
export default function VerdictPanel({ verdict, loading = false }: VerdictPanelProps) {
  if (loading) {
    return (
      <div className="flex flex-col gap-4">
        {[1, 2, 3].map(i => (
          <div
            key={i}
            className="h-40 animate-pulse rounded-xl border border-border/40 bg-muted/30"
          />
        ))}
      </div>
    )
  }

  if (!verdict || !verdict.final_verdict) {
    return (
      <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-border py-16 text-center">
        <Scale className="h-8 w-8 text-muted-foreground/40" />
        <p className="text-sm font-medium">No verdict yet</p>
        <p className="text-xs text-muted-foreground">
          Run an analysis to generate the adversarial evaluation.
        </p>
      </div>
    )
  }

  const confidence = verdict.confidence ?? 0
  // Backend returns confidence as 0-100; guard against 0-1 float from older data
  const normalizedConfidence = confidence <= 1 ? confidence * 100 : confidence

  return (
    <div className="flex flex-col gap-5">
      {/* Judge's final verdict — most prominent */}
      <div className="rounded-xl border border-primary/20 bg-primary/5 p-6">
        <div className="mb-4 flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10">
            <Scale className="h-4 w-4 text-primary" />
          </div>
          <div className="flex-1">
            <p className="text-sm font-semibold">Judge's Verdict</p>
            <p className="text-xs text-muted-foreground">Synthesised from both perspectives</p>
          </div>
          <Badge variant="outline" className="text-xs">
            {Math.round(normalizedConfidence)}% confidence
          </Badge>
        </div>

        <p className="text-sm leading-relaxed text-foreground/90 mb-5">
          {verdict.final_verdict}
        </p>

        <ConfidenceMeter confidence={normalizedConfidence} />
      </div>

      {/* Skeptic and Advocate side by side on larger screens */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <CaseCard
          icon={<ShieldAlert className="h-4 w-4 text-red-500" />}
          title="Skeptic's Case"
          titleColor="text-red-700 dark:text-red-400"
          borderColor="border-red-500/20"
          bgColor="bg-red-500/5"
          body={verdict.skeptic_case ?? ''}
          points={verdict.surviving_skeptic_points ?? []}
          pointsLabel="Surviving concerns"
          pointsColor="text-red-600 dark:text-red-400"
          pointIcon={<XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-500" />}
        />

        <CaseCard
          icon={<ShieldCheck className="h-4 w-4 text-emerald-500" />}
          title="Advocate's Case"
          titleColor="text-emerald-700 dark:text-emerald-400"
          borderColor="border-emerald-500/20"
          bgColor="bg-emerald-500/5"
          body={verdict.advocate_case ?? ''}
          points={verdict.surviving_advocate_points ?? []}
          pointsLabel="Strongest arguments"
          pointsColor="text-emerald-600 dark:text-emerald-400"
          pointIcon={<CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />}
        />
      </div>

      {/* Timestamp */}
      {verdict.created_at && (
        <p className="text-right text-xs text-muted-foreground">
          Evaluated{' '}
          {new Date(verdict.created_at).toLocaleDateString('en-US', {
            month: 'long', day: 'numeric', year: 'numeric',
          })}
        </p>
      )}
    </div>
  )
}
