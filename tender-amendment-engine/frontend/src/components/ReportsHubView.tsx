import { useEffect, useState } from 'react'
import { ArrowRight, Download, FileSpreadsheet, FileText, LoaderCircle } from 'lucide-react'
import { downloadCompliancePdf, getChecklist, getReport, listTenders } from '../api'
import { exportChecklistCsv } from '../lib/csv'
import { RISK_LEVEL_STYLE, formatTimestamp } from '../lib/display'
import type { TenderSummaryItem } from '../types'

export function ReportsHubView({
  onOpenTender,
}: {
  onOpenTender: (tenderId: string, filename: string) => void
}) {
  const [tenders, setTenders] = useState<TenderSummaryItem[]>([])
  const [loading, setLoading] = useState(true)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    listTenders(controller.signal)
      .then((rows) => {
        if (!controller.signal.aborted) setTenders(rows)
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Unable to load reports.')
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [])

  async function handlePdf(t: TenderSummaryItem) {
    setBusyId(`pdf:${t.tender_id}`)
    setError(null)
    setFeedback('')
    try {
      const blob = await downloadCompliancePdf(t.tender_id)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `compliance_report_${t.tender_id}.pdf`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      setFeedback(`Downloaded PDF report for ${t.filename}.`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'PDF download failed.')
    } finally {
      setBusyId(null)
    }
  }

  async function handleCsv(t: TenderSummaryItem) {
    setBusyId(`csv:${t.tender_id}`)
    setError(null)
    setFeedback('')
    try {
      const [state, rep] = await Promise.all([getChecklist(t.tender_id), getReport(t.tender_id)])
      exportChecklistCsv({
        tenderId: t.tender_id,
        tenderName: t.filename,
        checklist: state.checklist,
        impacts: rep.impacts,
      })
      setFeedback(`Exported revised checklist CSV for ${t.filename}.`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'CSV export failed.')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 px-4 pt-8 pb-16 sm:px-6">
      <header>
        <span className="td-tag-pink">Export Center</span>
        <h1 className="display-title mt-3">Reports &amp; Exports</h1>
        <p className="mt-1.5 max-w-2xl text-sm font-medium text-slate-700">
          Generate evidence-grounded PDF compliance reports and export revised bidder checklists as CSV straight from
          stored SQLite analysis records.
        </p>
      </header>

      {error && (
        <p role="alert" className="td-card bg-[#ffe5ea] px-4 py-2.5 text-xs font-bold text-[#881337]">
          {error}
        </p>
      )}
      {feedback && (
        <p role="status" className="td-card bg-[#2ee6a6] px-4 py-2.5 font-mono text-xs font-bold text-black">
          {feedback}
        </p>
      )}

      {loading ? (
        <div className="td-card flex items-center justify-center gap-2 py-16 text-sm font-bold text-black uppercase">
          <LoaderCircle className="size-5 animate-spin text-[#ff5ca8]" aria-hidden />
          Loading stored tenders…
        </div>
      ) : tenders.length === 0 ? (
        <div className="td-card border-dashed p-10 text-center text-sm font-medium text-slate-700">
          No stored tenders yet. Analyze a tender and corrigendum first to generate reports.
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {tenders.map((t) => (
            <article key={t.tender_id} className="td-card flex flex-col justify-between gap-4 p-5">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 font-mono text-[10px] font-bold text-slate-600 uppercase">
                    <FileText className="size-3.5 text-black" aria-hidden />
                    {t.tender_id}
                  </span>
                  <span className={`px-2 py-0.5 font-mono text-[10px] uppercase ${RISK_LEVEL_STYLE[t.overall_risk_level]}`}>
                    {t.overall_risk_level} ({t.overall_risk_score})
                  </span>
                </div>
                <h2 className="mt-2 truncate text-base font-bold text-black">{t.filename}</h2>
                <p className="mt-1 font-mono text-[11px] text-slate-600">
                  {t.clause_count} clauses · {t.corrigenda_count} corrigenda · {t.changes_count} changes ·{' '}
                  {formatTimestamp(t.created_at)}
                </p>
              </div>
              <div className="flex flex-wrap gap-2 border-t-2 border-black/15 pt-3">
                <button
                  type="button"
                  disabled={busyId !== null}
                  onClick={() => void handlePdf(t)}
                  className="td-btn-primary inline-flex items-center gap-1.5 px-3 py-2 text-[11px] uppercase disabled:opacity-50"
                >
                  {busyId === `pdf:${t.tender_id}` ? (
                    <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
                  ) : (
                    <Download className="size-3.5" aria-hidden />
                  )}
                  Download PDF
                </button>
                <button
                  type="button"
                  disabled={busyId !== null}
                  onClick={() => void handleCsv(t)}
                  className="td-btn-outline inline-flex items-center gap-1.5 px-3 py-2 text-[11px] uppercase disabled:opacity-50"
                >
                  {busyId === `csv:${t.tender_id}` ? (
                    <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
                  ) : (
                    <FileSpreadsheet className="size-3.5" aria-hidden />
                  )}
                  Export CSV
                </button>
                <button
                  type="button"
                  onClick={() => onOpenTender(t.tender_id, t.filename)}
                  className="td-btn-outline ml-auto inline-flex items-center gap-1 px-3 py-2 text-[11px] uppercase"
                >
                  Open
                  <ArrowRight className="size-3.5" aria-hidden />
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </main>
  )
}
