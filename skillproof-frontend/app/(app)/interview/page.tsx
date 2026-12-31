'use client'

import { useEffect, useState, useCallback } from 'react'
import { useSearchParams } from 'next/navigation'
import {
  Sparkles, Send, Loader2, CheckCircle2, XCircle,
  AlertCircle, RotateCcw, ChevronDown, ChevronUp,
  GitBranch, BarChart2, Clock, History,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { Progress } from '@/components/ui/progress'
import api from '@/lib/api'
import type { TargetRole } from '@/lib/types'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------
interface Scenario {
  target_repo?: string
  scenario: string
  what_a_strong_answer_shows: string
  difficulty: 'easy' | 'medium' | 'hard'
}

interface GenerateResponse {
  session_id: number
  scenario: Scenario
}

interface EvaluationResult {
  session_id: number
  quality_score: number
  reasoning: string
  pass_fail: 'pass' | 'fail'
  already_evaluated?: boolean
}

interface PastSession {
  id: number
  scenario?: Scenario
  candidate_answer?: string
  quality_score?: number
  reasoning?: string
  created_at: string
}

type PageState = 'idle' | 'generating' | 'answering' | 'evaluating' | 'done' | 'error'

// ---------------------------------------------------------------------------
// Difficulty badge
// ---------------------------------------------------------------------------
const DIFFICULTY_STYLE = {
  easy: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
  medium: 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-400',
  hard: 'border-red-500/30 bg-red-500/10 text-red-700 dark:text-red-400',
}

// ---------------------------------------------------------------------------
// Score ring — SVG circle that fills based on score
// ---------------------------------------------------------------------------
function ScoreRing({ score }: { score: number }) {
  const r = 36
  const circumference = 2 * Math.PI * r
  const filled = (score / 100) * circumference
  const color =
    score >= 70 ? '#10b981'
    : score >= 40 ? '#f59e0b'
    : '#ef4444'

  return (
    <div className="relative flex h-24 w-24 items-center justify-center">
      <svg width={96} height={96} className="-rotate-90">
        {/* Track */}
        <circle
          cx={48} cy={48} r={r}
          fill="none"
          stroke="hsl(var(--border))"
          strokeWidth={8}
          opacity={0.3}
        />
        {/* Fill */}
        <circle
          cx={48} cy={48} r={r}
          fill="none"
          stroke={color}
          strokeWidth={8}
          strokeLinecap="round"
          strokeDasharray={`${filled} ${circumference}`}
          style={{ transition: 'stroke-dasharray 0.6s ease' }}
        />
      </svg>
      {/* Score text */}
      <div className="absolute flex flex-col items-center">
        <span className="text-2xl font-bold tabular-nums" style={{ color }}>
          {score}
        </span>
        <span className="text-[9px] text-muted-foreground uppercase tracking-wide">/ 100</span>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Past session card
// ---------------------------------------------------------------------------
function PastSessionCard({ session }: { session: PastSession }) {
  const [expanded, setExpanded] = useState(false)
  const score = session.quality_score
  const passed = score !== undefined && score !== null && score >= 60

  return (
    <div className="rounded-xl border border-border/60 bg-card">
      <button
        type="button"
        onClick={() => setExpanded(v => !v)}
        className="flex w-full items-center gap-3 px-4 py-3 text-left"
      >
        {/* Score badge */}
        {score !== undefined && score !== null ? (
          <span className={cn(
            'flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-bold',
            passed
              ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
              : 'bg-red-500/15 text-red-600 dark:text-red-400',
          )}>
            {Math.round(score)}
          </span>
        ) : (
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-muted text-xs text-muted-foreground">
            —
          </span>
        )}

        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium">
            {session.scenario?.target_repo
              ? `Re: ${session.scenario.target_repo}`
              : 'General scenario'}
          </p>
          <p className="text-xs text-muted-foreground">
            {new Date(session.created_at).toLocaleDateString('en-US', {
              month: 'short', day: 'numeric', year: 'numeric',
            })}
          </p>
        </div>

        {score !== undefined && score !== null && (
          <Badge
            variant="outline"
            className={cn(
              'shrink-0 text-xs',
              passed
                ? 'border-emerald-500/30 text-emerald-600 dark:text-emerald-400'
                : 'border-red-500/30 text-red-600 dark:text-red-400',
            )}
          >
            {passed ? 'Pass' : 'Fail'}
          </Badge>
        )}

        {expanded
          ? <ChevronUp className="h-4 w-4 shrink-0 text-muted-foreground" />
          : <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
        }
      </button>

      {expanded && (
        <div className="border-t border-border/60 px-4 pb-4 pt-3 flex flex-col gap-3">
          {session.scenario?.scenario && (
            <div>
              <p className="mb-1 text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Scenario
              </p>
              <p className="text-sm">{session.scenario.scenario}</p>
            </div>
          )}
          {session.candidate_answer && (
            <div>
              <p className="mb-1 text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Your Answer
              </p>
              <p className="text-sm text-foreground/80 whitespace-pre-wrap">
                {session.candidate_answer}
              </p>
            </div>
          )}
          {session.reasoning && (
            <div>
              <p className="mb-1 text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Feedback
              </p>
              <p className="text-sm text-foreground/80">{session.reasoning}</p>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------
export default function InterviewPage() {
  const searchParams = useSearchParams()
  const targetRoleId = searchParams.get('role_id')
    ? Number(searchParams.get('role_id'))
    : undefined

  const [pageState, setPageState] = useState<PageState>('idle')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  // Generate
  const [sessionId, setSessionId] = useState<number | null>(null)
  const [scenario, setScenario] = useState<Scenario | null>(null)

  // Evaluate
  const [answer, setAnswer] = useState('')
  const [result, setResult] = useState<EvaluationResult | null>(null)

  // Role picker
  const [roles, setRoles] = useState<TargetRole[]>([])
  const [selectedRoleId, setSelectedRoleId] = useState<number | undefined>(targetRoleId)

  // History
  const [sessions, setSessions] = useState<PastSession[]>([])
  const [loadingSessions, setLoadingSessions] = useState(true)
  const [showHistory, setShowHistory] = useState(false)

  // Load roles and session history on mount
  useEffect(() => {
    api.get<TargetRole[]>('/api/target-roles')
      .then(setRoles)
      .catch(() => {})

    api.get<PastSession[]>('/api/interview/sessions')
      .then(setSessions)
      .catch(() => {})
      .finally(() => setLoadingSessions(false))
  }, [])

  const handleGenerate = useCallback(async () => {
    setPageState('generating')
    setErrorMsg(null)
    setScenario(null)
    setResult(null)
    setAnswer('')
    setSessionId(null)

    try {
      const params = selectedRoleId
        ? `?target_role_id=${selectedRoleId}`
        : ''
      const data = await api.post<GenerateResponse>(
        `/api/interview/generate${params}`,
      )
      setScenario(data.scenario)
      setSessionId(data.session_id)
      setPageState('answering')
    } catch (err: unknown) {
      const msg =
        (err as { response?: { data?: { detail?: string } } })
          ?.response?.data?.detail ?? 'Failed to generate scenario — try again.'
      setErrorMsg(msg)
      setPageState('error')
    }
  }, [selectedRoleId])

  const handleEvaluate = useCallback(async () => {
    if (!sessionId || !answer.trim()) return
    setPageState('evaluating')
    setErrorMsg(null)

    try {
      const data = await api.post<EvaluationResult>(
        `/api/interview/${sessionId}/evaluate`,
        { candidate_answer: answer.trim() },
      )
      setResult(data)
      setPageState('done')

      // Prepend to local sessions list
      setSessions(prev => [{
        id: data.session_id,
        scenario: scenario ?? undefined,
        candidate_answer: answer.trim(),
        quality_score: data.quality_score,
        reasoning: data.reasoning,
        created_at: new Date().toISOString(),
      }, ...prev])
    } catch (err: unknown) {
      const msg =
        (err as { response?: { data?: { detail?: string } } })
          ?.response?.data?.detail ?? 'Evaluation failed — try again.'
      setErrorMsg(msg)
      setPageState('error')
    }
  }, [sessionId, answer, scenario])

  const handleReset = useCallback(() => {
    setPageState('idle')
    setScenario(null)
    setSessionId(null)
    setAnswer('')
    setResult(null)
    setErrorMsg(null)
  }, [])

  const isLoading = pageState === 'generating' || pageState === 'evaluating'
  const charCount = answer.length
  const MIN_ANSWER = 50 // characters

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      {/* ── Header ── */}
      <div className="border-b border-border/60 bg-card/50 px-6 py-4">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h1 className="text-xl font-bold tracking-tight">Interview Probe</h1>
            <p className="text-sm text-muted-foreground">
              Scenario grounded in your actual repos — not generic algorithms
            </p>
          </div>

          {/* History toggle */}
          <Button
            variant="outline"
            size="sm"
            onClick={() => setShowHistory(v => !v)}
            className="gap-2 shrink-0"
          >
            <History className="h-3.5 w-3.5" />
            History
            {sessions.length > 0 && (
              <Badge variant="secondary" className="text-xs">
                {sessions.length}
              </Badge>
            )}
          </Button>
        </div>
      </div>

      <div className="flex flex-1 gap-6 p-6">
        {/* ── Main column ── */}
        <div className="flex flex-1 flex-col gap-6 min-w-0">
          {/* Role selector + generate button */}
          {(pageState === 'idle' || pageState === 'error') && (
            <div className="rounded-xl border border-border/60 bg-card p-6">
              <p className="mb-4 text-sm font-semibold">
                Generate a Scenario
              </p>

              {/* Optional role selector */}
              {roles.length > 0 && (
                <div className="mb-4 flex flex-col gap-1.5">
                  <label className="text-xs font-medium text-muted-foreground">
                    Focus on a target role (optional)
                  </label>
                  <select
                    value={selectedRoleId ?? ''}
                    onChange={e =>
                      setSelectedRoleId(e.target.value ? Number(e.target.value) : undefined)
                    }
                    className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus:border-ring focus:ring-2 focus:ring-ring/20"
                  >
                    <option value="">No specific role — general scenario</option>
                    {roles.map(r => (
                      <option key={r.id} value={r.id}>
                        {r.role_title}{r.company_name ? ` @ ${r.company_name}` : ''}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {errorMsg && (
                <div className="mb-4 flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/8 px-4 py-3 text-sm text-destructive">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{errorMsg}</span>
                </div>
              )}

              <Button onClick={handleGenerate} className="gap-2 w-full sm:w-auto">
                <Sparkles className="h-4 w-4" />
                Generate Scenario
              </Button>

              <p className="mt-3 text-xs text-muted-foreground">
                The AI picks a gap from your analysis and designs a scenario around one
                of your actual repos. Runs through your LLM — takes 5–10 seconds.
              </p>
            </div>
          )}

          {/* Generating skeleton */}
          {pageState === 'generating' && (
            <div className="rounded-xl border border-border/60 bg-card p-6">
              <div className="flex items-center gap-3 mb-4">
                <Loader2 className="h-5 w-5 animate-spin text-primary" />
                <p className="text-sm font-medium">Generating your scenario…</p>
              </div>
              <Skeleton className="h-4 w-full mb-2 rounded" />
              <Skeleton className="h-4 w-5/6 mb-2 rounded" />
              <Skeleton className="h-4 w-4/6 rounded" />
            </div>
          )}

          {/* Scenario card */}
          {scenario && (pageState === 'answering' || pageState === 'done') && (
            <div className="rounded-xl border border-primary/20 bg-primary/5 p-6">
              <div className="mb-4 flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-primary">Your Scenario</span>
                {scenario.difficulty && (
                  <Badge
                    variant="outline"
                    className={cn(
                      'text-xs capitalize',
                      DIFFICULTY_STYLE[scenario.difficulty],
                    )}
                  >
                    {scenario.difficulty}
                  </Badge>
                )}
                {scenario.target_repo && (
                  <span className="flex items-center gap-1 text-xs text-muted-foreground">
                    <GitBranch className="h-3 w-3" />
                    <span className="font-mono">{scenario.target_repo}</span>
                  </span>
                )}
              </div>

              {/* Question */}
              <p className="text-sm leading-relaxed mb-5">{scenario.scenario}</p>

              {/* What a strong answer looks like */}
              <details className="group">
                <summary className="flex cursor-pointer items-center gap-2 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors list-none">
                  <ChevronDown className="h-3.5 w-3.5 transition-transform group-open:rotate-180" />
                  What a strong answer demonstrates
                </summary>
                <p className="mt-2 text-xs text-muted-foreground leading-relaxed pl-5">
                  {scenario.what_a_strong_answer_shows}
                </p>
              </details>
            </div>
          )}

          {/* Answer textarea */}
          {pageState === 'answering' && (
            <div className="flex flex-col gap-3">
              <div className="flex items-center justify-between">
                <label className="text-sm font-semibold">Your Answer</label>
                <span className={cn(
                  'text-xs tabular-nums',
                  charCount >= MIN_ANSWER ? 'text-muted-foreground' : 'text-amber-600',
                )}>
                  {charCount} chars {charCount < MIN_ANSWER && `(min ${MIN_ANSWER})`}
                </span>
              </div>
              <textarea
                value={answer}
                onChange={e => setAnswer(e.target.value)}
                placeholder="Write your answer here. Be specific — reference actual code, decisions, and trade-offs from your work. The more concrete, the higher the score."
                rows={8}
                className="w-full resize-y rounded-xl border border-border bg-background px-4 py-3 text-sm outline-none transition-colors placeholder:text-muted-foreground/50 focus:border-ring focus:ring-2 focus:ring-ring/20"
              />
              <div className="flex items-center gap-3">
                <Button
                  onClick={handleEvaluate}
                  disabled={answer.trim().length < MIN_ANSWER || isLoading}
                  className="gap-2"
                >
                  {isLoading ? (
                    <><Loader2 className="h-4 w-4 animate-spin" />Evaluating…</>
                  ) : (
                    <><Send className="h-4 w-4" />Submit Answer</>
                  )}
                </Button>
                <Button variant="ghost" size="sm" onClick={handleReset}>
                  Try a different scenario
                </Button>
              </div>
            </div>
          )}

          {/* Evaluating state */}
          {pageState === 'evaluating' && (
            <div className="flex items-center gap-3 rounded-xl border border-border/60 bg-card px-5 py-4">
              <Loader2 className="h-5 w-5 animate-spin text-primary shrink-0" />
              <div>
                <p className="text-sm font-medium">Evaluating your answer…</p>
                <p className="text-xs text-muted-foreground">
                  The AI is scoring your response. Takes a few seconds.
                </p>
              </div>
            </div>
          )}

          {/* Result card */}
          {pageState === 'done' && result && (
            <div className="rounded-xl border border-border/60 bg-card overflow-hidden">
              {/* Score header */}
              <div className={cn(
                'flex items-center gap-6 px-6 py-5',
                result.pass_fail === 'pass'
                  ? 'bg-emerald-500/8 border-b border-emerald-500/20'
                  : 'bg-red-500/8 border-b border-red-500/20',
              )}>
                <ScoreRing score={Math.round(result.quality_score)} />

                <div className="flex flex-col gap-2">
                  <div className="flex items-center gap-2">
                    {result.pass_fail === 'pass' ? (
                      <CheckCircle2 className="h-5 w-5 text-emerald-500" />
                    ) : (
                      <XCircle className="h-5 w-5 text-red-500" />
                    )}
                    <span className={cn(
                      'text-lg font-bold',
                      result.pass_fail === 'pass'
                        ? 'text-emerald-700 dark:text-emerald-400'
                        : 'text-red-700 dark:text-red-400',
                    )}>
                      {result.pass_fail === 'pass' ? 'Passed' : 'Needs Improvement'}
                    </span>
                  </div>

                  {/* Score bar */}
                  <div className="w-48">
                    <Progress
                      value={result.quality_score}
                      className={cn(
                        'h-1.5',
                        result.pass_fail === 'pass'
                          ? '[&_[data-slot=progress-indicator]]:bg-emerald-500'
                          : '[&_[data-slot=progress-indicator]]:bg-red-500',
                      )}
                    />
                  </div>

                  <p className="text-xs text-muted-foreground">
                    Score ≥ 70 is strong · ≥ 60 passes · &lt; 60 needs work
                  </p>
                </div>
              </div>

              {/* Reasoning */}
              <div className="px-6 py-4">
                <p className="mb-1 text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Feedback
                </p>
                <p className="text-sm leading-relaxed">{result.reasoning}</p>
              </div>

              {/* Actions */}
              <div className="flex gap-3 border-t border-border/60 px-6 py-4">
                <Button onClick={handleReset} className="gap-2">
                  <RotateCcw className="h-4 w-4" />
                  New Scenario
                </Button>
                <Button variant="outline" size="sm" onClick={() => setPageState('answering')}>
                  Revise Answer
                </Button>
              </div>
            </div>
          )}

          {/* Error state */}
          {pageState === 'error' && errorMsg && (
            <div className="flex items-start gap-3 rounded-xl border border-destructive/30 bg-destructive/8 px-5 py-4">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-destructive" />
              <div className="flex flex-col gap-1">
                <p className="text-sm font-medium text-destructive">Something went wrong</p>
                <p className="text-xs text-destructive/80">{errorMsg}</p>
              </div>
            </div>
          )}
        </div>

        {/* ── History panel ── */}
        {showHistory && (
          <div className="w-80 shrink-0 flex flex-col gap-3">
            <div className="flex items-center gap-2">
              <History className="h-4 w-4 text-muted-foreground" />
              <p className="text-sm font-semibold">Past Sessions</p>
            </div>

            {loadingSessions ? (
              <div className="flex flex-col gap-2">
                {[1, 2, 3].map(i => (
                  <Skeleton key={i} className="h-14 rounded-xl" />
                ))}
              </div>
            ) : sessions.length === 0 ? (
              <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-border py-10 text-center">
                <BarChart2 className="h-7 w-7 text-muted-foreground/30" />
                <p className="text-xs text-muted-foreground">
                  No sessions yet. Generate your first scenario.
                </p>
              </div>
            ) : (
              <div className="flex flex-col gap-2">
                {sessions.map(s => (
                  <PastSessionCard key={s.id} session={s} />
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
