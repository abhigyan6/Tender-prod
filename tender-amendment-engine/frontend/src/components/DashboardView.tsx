import { useEffect, useState } from 'react'
import {
  Activity,
  AlertOctagon,
  ArrowRight,
  BarChart3,
  ClipboardCheck,
  FilePlus2,
  FolderKanban,
  GitCompareArrows,
  LoaderCircle,
  UserCheck,
} from 'lucide-react'
import { getDashboardSummary } from '../api'
import type { PlatformDashboardSummary, RiskLevel } from '../types'
import { RISK_LEVEL_STYLE, formatTimestamp } from '../lib/display'
import { ProvenanceBadge } from './Badges'

const LEVEL_ORDER: RiskLevel[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']
const BAR_COLORS: Record<RiskLevel, string> = {
  CRITICAL: 'bg-[#ff3b5c]',
  HIGH: 'bg-[#ffe14d]',
  MEDIUM: 'bg-[#ff5ca8]',
  LOW: 'bg-[#2ee6a6]',
}

export function DashboardView({
  onNewTender,
  onOpenWorkspace,
  onOpenTender,
  onOpenReview,
  onOpenEval,
}: {
  onNewTender: () => void
  onOpenWorkspace: () => void
  onOpenTender: (tenderId: string, filename: string) => void
  onOpenReview: () => void
  onOpenEval: () => void
}) {
  const [summary, setSummary] = useState<PlatformDashboardSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getDashboardSummary(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setSummary(data)
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Unable to load dashboard summary.')
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [])

  if (loading) {
    return (
      <main className="mx-auto flex w-full max-w-6xl items-center justify-center gap-3 px-4 py-24 text-sm font-bold text-black uppercase">
        <LoaderCircle className="size-5 animate-spin text-[#ff5ca8]" aria-hidden />
        Loading live platform metrics…
      </main>
    )
  }

  if (error || !summary) {
    return (
      <main className="mx-auto w-full max-w-5xl px-4 py-12 sm:px-6">
        <div role="alert" className="td-card bg-[#ffe5ea] p-6 text-sm text-black">
          <p className="font-display text-lg uppercase">Couldn’t Load Dashboard Metrics</p>
          <p className="mt-1 text-slate-800">{error || 'Backend did not return a valid summary.'}</p>
          <button
            type="button"
            onClick={onNewTender}
            className="td-btn-primary mt-4 inline-flex items-center gap-2 px-4 py-2 text-xs uppercase"
          >
            Go to New Analysis
          </button>
        </div>
      </main>
    )
  }

  const maxRiskCount = Math.max(1, ...LEVEL_ORDER.map((l) => summary.risk_distribution[l] ?? 0))
  const activeAnalyses = summary.tenders.filter((t) => t.processing_status === 'ANALYZED').length
  const pendingTenders = summary.tenders.filter((t) => t.pending_reviews_count > 0)

  const tickerText = `TENDERS: ${summary.total_tenders}  •  AMENDMENTS: ${summary.amendments_analyzed}  •  CHANGES: ${summary.detected_changes}  •  HIGH RISK: ${summary.high_risk_changes}  •  PENDING REVIEWS: ${summary.pending_reviews}  •  `

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 px-4 pt-6 pb-16 sm:px-6">
      {/* Bold HighKernel-inspired Editorial Hero */}
      <section className="td-card-lg overflow-hidden">
        <div className="grid lg:grid-cols-[1.35fr_0.65fr]">
          <div className="p-6 sm:p-8">
            <span className="td-tag-pink">
              <span className="size-2 rounded-full bg-black" aria-hidden />
              Tender Intelligence Active
            </span>
            <h1 className="td-display mt-5 text-[clamp(2.2rem,5.2vw,4rem)] text-black">
              Amendment.
              <br />
              <span className="td-outline-highlight my-1">Impact.</span>
              <br />
              Clarity.
            </h1>
            <p className="td-accent-left mt-5 max-w-xl pl-4 text-sm leading-relaxed font-semibold tracking-wide text-black uppercase sm:text-[15px]">
              Evidence-grounded corrigendum analysis, bid risk intelligence, version lineage, and human-verified
              compliance — powered by your real tender documents.
            </p>
            <div className="mt-6 flex flex-wrap gap-3">
              <button
                type="button"
                onClick={onNewTender}
                className="td-btn-primary inline-flex items-center gap-2 px-5 py-3 text-xs uppercase sm:text-sm"
              >
                <FilePlus2 className="size-4" aria-hidden />
                Start New Analysis
              </button>
              <button
                type="button"
                onClick={onOpenReview}
                className="td-btn-outline inline-flex items-center gap-2 px-4 py-3 text-xs uppercase sm:text-sm"
              >
                <ClipboardCheck className="size-4" aria-hidden />
                Review Queue ({summary.pending_reviews})
              </button>
              <button
                type="button"
                onClick={onOpenEval}
                className="td-btn-outline inline-flex items-center gap-2 px-4 py-3 text-xs uppercase sm:text-sm"
              >
                <BarChart3 className="size-4" aria-hidden />
                AI Benchmark
              </button>
            </div>
          </div>

          {/* Right Accent Summary Column */}
          <div className="td-stripe-pink flex flex-col justify-between border-t-2 border-black p-6 lg:border-t-0 lg:border-l-2">
            <div className="border-2 border-black bg-[#ffe14d] px-3 py-1.5 font-mono text-[11px] font-bold tracking-wider text-black uppercase shadow-[3px_3px_0_#0a0a0a] w-fit">
              Live SQLite Portfolio
            </div>
            <div className="mt-6 space-y-3 border-2 border-black bg-white p-4 shadow-[4px_4px_0_#0a0a0a]">
              <div className="flex items-center justify-between border-b-2 border-black/15 pb-2 text-xs">
                <span className="font-mono font-bold text-slate-600 uppercase">Analyzed Tenders</span>
                <span className="font-display text-xl text-black">{activeAnalyses}</span>
              </div>
              <div className="flex items-center justify-between border-b-2 border-black/15 pb-2 text-xs">
                <span className="font-mono font-bold text-slate-600 uppercase">High / Critical Risks</span>
                <span className="font-display text-xl text-[#e11d48]">{summary.high_risk_changes}</span>
              </div>
              <div className="flex items-center justify-between text-xs">
                <span className="font-mono font-bold text-slate-600 uppercase">Pending Human Sign-Off</span>
                <span className="font-display text-xl text-black">{summary.pending_reviews}</span>
              </div>
            </div>
          </div>
        </div>

        {/* Crisp Marquee Strip */}
        <div className="overflow-hidden border-t-2 border-black bg-black py-1.5 font-mono text-[11px] font-bold tracking-widest text-white uppercase">
          <div className="td-marquee-track">
            <span className="pr-8">{tickerText}</span>
            <span className="pr-8">{tickerText}</span>
            <span className="pr-8">{tickerText}</span>
            <span className="pr-8">{tickerText}</span>
          </div>
        </div>
      </section>

      {/* Live KPI Cards */}
      <section className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5" aria-label="Platform metrics">
        {[
          { label: 'Total Tenders', value: summary.total_tenders, icon: FolderKanban, chip: 'bg-white' },
          { label: 'Amendments', value: summary.amendments_analyzed, icon: GitCompareArrows, chip: 'bg-[#fff0f7]' },
          { label: 'Changes Found', value: summary.detected_changes, icon: Activity, chip: 'bg-white' },
          { label: 'High / Critical', value: summary.high_risk_changes, icon: AlertOctagon, chip: 'bg-[#ffe5ea]' },
          { label: 'Pending Review', value: summary.pending_reviews, icon: UserCheck, chip: 'bg-[#fff8cc]' },
        ].map(({ label, value, icon: Icon, chip }) => (
          <div key={label} className={`td-card ${chip} p-4`}>
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[10px] font-bold tracking-wider text-black uppercase">{label}</span>
              <span className="flex size-7 items-center justify-center border-[1.5px] border-black bg-white">
                <Icon className="size-3.5 text-black" aria-hidden />
              </span>
            </div>
            <p className="font-display mt-3 text-3xl text-black tabular-nums">{value}</p>
          </div>
        ))}
      </section>

      <div className="grid gap-5 lg:grid-cols-[1.25fr_0.75fr]">
        {/* Recent Tender Analyses */}
        <section className="td-card p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b-2 border-black pb-3">
            <h2 className="font-display text-lg text-black uppercase">Recent Tender Analyses</h2>
            <button
              type="button"
              onClick={onOpenWorkspace}
              className="td-btn-outline inline-flex items-center gap-1.5 px-3 py-1.5 text-[11px] uppercase"
            >
              Manage All
              <ArrowRight className="size-3.5" aria-hidden />
            </button>
          </div>
          {summary.tenders.length === 0 ? (
            <div className="border-2 border-dashed border-black bg-[#f6f6f4] px-5 py-10 text-center">
              <p className="font-heading text-sm font-bold text-black uppercase">No tender analyses stored yet</p>
              <p className="mt-1 text-xs text-slate-600">
                Upload an original tender PDF and corrigendum to populate live risk intelligence and version history.
              </p>
              <button
                type="button"
                onClick={onNewTender}
                className="td-btn-primary mt-4 inline-flex items-center gap-2 px-4 py-2 text-xs uppercase"
              >
                <FilePlus2 className="size-3.5" aria-hidden />
                Upload First Tender
              </button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b-2 border-black bg-[#f6f6f4] font-mono text-[10px] font-bold tracking-wider text-black uppercase">
                    <th className="px-3 py-2">Document</th>
                    <th className="px-3 py-2">Clauses</th>
                    <th className="px-3 py-2">Corrigenda</th>
                    <th className="px-3 py-2">Risk</th>
                    <th className="px-3 py-2">Review</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-black/15">
                  {summary.tenders.slice(0, 7).map((t) => (
                    <tr
                      key={t.tender_id}
                      onClick={() => onOpenTender(t.tender_id, t.filename)}
                      className="cursor-pointer hover:bg-[#fff0f7]"
                    >
                      <td className="px-3 py-2.5">
                        <p className="max-w-[240px] truncate font-bold text-black">{t.filename}</p>
                        <p className="font-mono text-[10px] text-slate-500">{t.tender_id}</p>
                      </td>
                      <td className="px-3 py-2.5 font-mono font-bold text-black tabular-nums">{t.clause_count}</td>
                      <td className="px-3 py-2.5 font-mono font-bold text-black tabular-nums">{t.corrigenda_count}</td>
                      <td className="px-3 py-2.5">
                        <span
                          className={`inline-block px-2 py-0.5 font-mono text-[10px] uppercase ${RISK_LEVEL_STYLE[t.overall_risk_level]}`}
                        >
                          {t.overall_risk_level} {t.overall_risk_score}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 font-mono font-bold text-black tabular-nums">
                        {t.pending_reviews_count}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Right Column: Risk Distribution + Pending Queue + Recent Activity */}
        <div className="space-y-5">
          <section className="td-card p-5">
            <h2 className="font-display mb-3 border-b-2 border-black pb-2 text-base text-black uppercase">
              Risk Distribution
            </h2>
            <div className="space-y-3">
              {LEVEL_ORDER.map((lvl) => {
                const count = summary.risk_distribution[lvl] ?? 0
                const width = count > 0 ? Math.max(8, Math.round((count / maxRiskCount) * 100)) : 0
                return (
                  <div key={lvl} className="flex items-center gap-3 text-xs">
                    <span className="w-20 font-mono font-bold text-black uppercase">{lvl}</span>
                    <div className="h-4 flex-1 border-2 border-black bg-[#f6f6f4]">
                      <div className={`h-full border-r-2 border-black ${BAR_COLORS[lvl]}`} style={{ width: `${width}%` }} />
                    </div>
                    <span className="w-7 text-right font-mono font-bold text-black tabular-nums">{count}</span>
                  </div>
                )
              })}
            </div>
          </section>

          <section className="td-card bg-[#fff8cc] p-5">
            <div className="mb-3 flex items-center justify-between gap-2 border-b-2 border-black pb-2">
              <h2 className="font-display text-base text-black uppercase">Pending Reviews</h2>
              <button
                type="button"
                onClick={onOpenReview}
                className="font-mono text-[10px] font-bold text-black uppercase underline"
              >
                Open Queue
              </button>
            </div>
            {pendingTenders.length === 0 ? (
              <p className="text-xs font-medium text-slate-700">All checklist items across stored tenders are verified.</p>
            ) : (
              <ul className="space-y-2 text-xs">
                {pendingTenders.slice(0, 4).map((t) => (
                  <li key={t.tender_id}>
                    <button
                      type="button"
                      onClick={() => onOpenTender(t.tender_id, t.filename)}
                      className="flex w-full items-center justify-between gap-2 border-2 border-black bg-white px-3 py-2 text-left hover:bg-[#ffe14d]"
                    >
                      <span className="min-w-0 truncate font-bold text-black">{t.filename}</span>
                      <span className="shrink-0 font-mono text-[10px] font-bold text-black">
                        {t.pending_reviews_count} due
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="td-card p-5">
            <h2 className="font-display mb-3 border-b-2 border-black pb-2 text-base text-black uppercase">
              Recent Activity
            </h2>
            {summary.recent_activity.length === 0 ? (
              <p className="text-xs text-slate-600">No audit events recorded yet.</p>
            ) : (
              <ol className="space-y-2.5 text-xs">
                {summary.recent_activity.slice(0, 5).map((evt) => (
                  <li key={evt.event_id} className="border-2 border-black bg-[#f6f6f4] p-2.5">
                    <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-slate-600">
                      <span className="font-mono font-bold text-black uppercase">{evt.action}</span>
                      <ProvenanceBadge source={evt.verification_source} />
                      <span className="ml-auto font-mono">{formatTimestamp(evt.timestamp)}</span>
                    </div>
                    <p className="mt-1 text-slate-800">
                      <strong className="text-black">{evt.actor}</strong> · {evt.entity_type}:{evt.entity_id}
                      {evt.new_value ? ` → ${evt.new_value}` : ''}
                    </p>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
      </div>
    </main>
  )
}
