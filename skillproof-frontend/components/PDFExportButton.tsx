'use client'

import { useState } from 'react'
import { Download, Loader2, AlertCircle, FileText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

interface PDFExportButtonProps {
  targetRoleId?: number
  disabled?: boolean
  variant?: 'default' | 'outline' | 'ghost'
  size?: 'default' | 'sm' | 'lg'
  className?: string
}

type ExportState = 'idle' | 'loading' | 'error'

export default function PDFExportButton({
  targetRoleId,
  disabled = false,
  variant = 'outline',
  size = 'default',
  className,
}: PDFExportButtonProps) {
  const [state, setState] = useState<ExportState>('idle')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  async function handleExport() {
    if (state === 'loading') return
    setState('loading')
    setErrorMsg(null)

    try {
      // Build URL — target_role_id is optional
      const params = new URLSearchParams()
      if (targetRoleId) params.set('target_role_id', String(targetRoleId))
      const url = `/api/analysis/export/pdf${params.size ? `?${params}` : ''}`

      // Use fetch directly — Axios doesn't handle binary blobs cleanly
      const { getAccessToken } = await import('@/lib/auth')
      const token = getAccessToken()

      const res = await fetch(url, {
        method: 'GET',
        headers: {
          Authorization: token ? `Bearer ${token}` : '',
          Accept: 'application/pdf',
        },
      })

      if (!res.ok) {
        // Try to read error detail from JSON body
        let detail = `Server returned ${res.status}`
        try {
          const json = await res.json()
          detail = json?.detail ?? detail
        } catch {
          // ignore parse error
        }
        throw new Error(detail)
      }

      // Stream response into a Blob and trigger download
      const blob = await res.blob()
      const objectUrl = URL.createObjectURL(blob)

      // Extract filename from Content-Disposition if present, else build one
      const disposition = res.headers.get('Content-Disposition') ?? ''
      const match = disposition.match(/filename[^;=\n]*=((['"]).*?\2|[^;\n]*)/)
      const filename = match?.[1]?.replace(/['"]/g, '') ?? `skillproof-report.pdf`

      const anchor = document.createElement('a')
      anchor.href = objectUrl
      anchor.download = filename
      document.body.appendChild(anchor)
      anchor.click()
      document.body.removeChild(anchor)

      // Revoke after a short delay so the download starts
      setTimeout(() => URL.revokeObjectURL(objectUrl), 5000)

      setState('idle')
    } catch (err: unknown) {
      const msg =
        err instanceof Error ? err.message : 'PDF generation failed — try again.'
      setErrorMsg(msg)
      setState('error')

      // Auto-clear error after 6 seconds
      setTimeout(() => {
        setState('idle')
        setErrorMsg(null)
      }, 6000)
    }
  }

  return (
    <div className={cn('flex flex-col items-start gap-1.5', className)}>
      <Button
        variant={variant}
        size={size}
        onClick={handleExport}
        disabled={disabled || state === 'loading'}
        className="gap-2"
      >
        {state === 'loading' ? (
          <>
            <Loader2 className="h-4 w-4 animate-spin" />
            Generating PDF…
          </>
        ) : state === 'error' ? (
          <>
            <AlertCircle className="h-4 w-4 text-destructive" />
            Export Failed
          </>
        ) : (
          <>
            <FileText className="h-4 w-4" />
            Export PDF
            <Download className="h-3.5 w-3.5 opacity-60" />
          </>
        )}
      </Button>

      {errorMsg && (
        <p className="flex items-center gap-1.5 text-xs text-destructive">
          <AlertCircle className="h-3 w-3 shrink-0" />
          {errorMsg}
        </p>
      )}
    </div>
  )
}
