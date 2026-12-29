import { useEffect, useMemo, useState } from 'react'
import {
  ArrowRight,
  ArrowUpDown,
  FilePlus2,
  FolderKanban,
  LoaderCircle,
  Search,
  Trash2,
} from 'lucide-react'
import { deleteTender, listTenders } from '../api'
import type { TenderSummaryItem } from '../types'
import { RISK_LEVEL_STYLE, formatTimestamp } from '../lib/display'

type SortKey = 'created_at' | 'overall_risk_score' | 'clause_count' | 'pending_reviews_count'

export function WorkspaceListView({
  mode = 'workspace',
  onNewTender,
  onOpenTender,
}: {
  mode?: 'workspace' | 'history'
  onNewTender: () => void
  onOpenTender: (tenderId: string, filename: string) => void
}) {
  const [tenders, setTenders] = useState<TenderSummaryItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<'ALL' | 'ANALYZED' | 'INGESTED'>('ALL')
  const [sortBy, setSortBy] = useState<SortKey>('created_at')
  const [deletingId, setDeletingId] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    listTenders(controller.signal)
      .then((rows) => {
        if (!controller.signal.aborted) setTenders(rows)
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Unable to load tender workspaces.')
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    const rows = tenders.filter((t) => {
      if (statusFilter !== 'ALL' && t.processing_status !== statusFilter) return false
      if (!q) return true
      return (
        t.filename.toLowerCase().includes(q) ||
        t.tender_id.toLowerCase().includes(q) ||
        t.overall_risk_level.toLowerCase().includes(q)
      )
    })
    return [...rows].sort((a, b) => {
      if (sortBy === 'created_at') return b.created_at.localeCompare(a.created_at)
      return Number(b[sortBy]) - Number(a[sortBy])
    })
  }, [tenders, query, statusFilter, sortBy])

  async function handleDelete(tenderId: string, filename: string) {
    if (
      !window.confirm(
        `Delete tender workspace "${filename}" and all associated corrigenda, risks, and audit events?`,
      )
    ) {
      return
    }
    setDeletingId(tenderId)
    setError(null)
    try {
      await deleteTender(tenderId)
      setTenders((prev) => prev.filter((t) => t.tender_id !== tenderId))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete tender workspace.')
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 px-4 pt-8 pb-16 sm:px-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="td-tag-pink">{mode === 'history' ? 'Audit Archive' : 'Portfolio'}</span>
          <h1 className="display-title mt-3">{mode === 'history' ? 'Analysis History' : 'My Tenders'}</h1>
          <p className="mt-1.5 text-sm font-medium text-slate-700">
            {mode === 'history'
              ? 'Chronological archive of all stored tender ingestion and corrigendum analysis runs.'
              : 'Create, search, open, and manage tender projects and their associated corrigenda.'}
          </p>
        </div>
        <button
          type="button"
          onClick={onNewTender}
          className="td-btn-primary inline-flex items-center gap-2 px-5 py-2.5 text-xs uppercase"
        >
          <FilePlus2 className="size-4" aria-hidden />
          New Tender
        </button>
      </header>

      {loading ? (
        <div className="td-card flex items-center justify-center gap-2 py-16 text-sm font-bold text-black uppercase">
          <LoaderCircle className="size-5 animate-spin text-[#ff5ca8]" aria-hidden />
          Loading workspaces…
        </div>
      ) : (
        <>
          {/* Filter Toolbar */}
          <div className="flex flex-wrap items-stretch gap-3">
            <div className="relative min-w-[240px] flex-1 max-w-md">
              <Search
                className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-black"
                aria-hidden
              />
              <input
                type="search"
                placeholder="Search filename, tender ID, or risk level…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="h-10 w-full border-2 border-black bg-white pr-3 pl-9 text-xs font-medium text-black focus:bg-[#fff0f7]"
              />
            </div>

            <select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as 'ALL' | 'ANALYZED' | 'INGESTED')}
              className="h-10 border-2 border-black bg-white px-3 font-mono text-xs font-bold text-black uppercase"
            >
              <option value="ALL">All Statuses</option>
              <option value="ANALYZED">Analyzed</option>
              <option value="INGESTED">Ingested Only</option>
            </select>

            <div className="inline-flex h-10 items-center gap-1.5 border-2 border-black bg-white px-2.5">
              <ArrowUpDown className="size-3.5 text-black" aria-hidden />
              <select
                aria-label="Sort tenders"
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as SortKey)}
                className="h-full bg-transparent font-mono text-xs font-bold text-black uppercase focus:outline-none"
              >
                <option value="created_at">Newest First</option>
                <option value="overall_risk_score">Highest Risk</option>
                <option value="pending_reviews_count">Most Pending Reviews</option>
                <option value="clause_count">Most Clauses</option>
              </select>
            </div>
          </div>

          {error && (
            <p role="alert" className="td-card bg-[#ffe5ea] px-4 py-2.5 text-xs font-bold text-[#881337]">
              {error}
            </p>
          )}

          {filtered.length === 0 ? (
            <div className="td-card border-dashed px-6 py-12 text-center">
              <FolderKanban className="mx-auto size-9 text-black" aria-hidden />
              <p className="mt-3 font-heading text-sm font-bold text-black uppercase">
                {tenders.length === 0 ? 'No tender workspaces yet' : 'No workspaces match your filters'}
              </p>
            </div>
          ) : (
            <div className="td-card overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b-2 border-black bg-[#ffe14d] font-mono text-[10px] font-bold tracking-wider text-black uppercase">
                    <th className="px-4 py-3">Tender Document</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Clauses</th>
                    <th className="px-4 py-3">Corrigenda</th>
                    <th className="px-4 py-3">Risk Score</th>
                    <th className="px-4 py-3">Pending</th>
                    <th className="px-4 py-3">Created</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-black/15">
                  {filtered.map((t) => (
                    <tr key={t.tender_id} className="hover:bg-[#fff0f7]">
                      <td className="px-4 py-3">
                        <p className="font-bold text-black">{t.filename}</p>
                        <p className="font-mono text-[10px] text-slate-600">{t.tender_id}</p>
                      </td>
                      <td className="px-4 py-3">
                        <span className="border-[1.5px] border-black bg-[#f6f6f4] px-2 py-0.5 font-mono text-[10px] font-bold text-black uppercase">
                          {t.processing_status}
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono font-bold text-black tabular-nums">{t.clause_count}</td>
                      <td className="px-4 py-3 font-mono font-bold text-black tabular-nums">{t.corrigenda_count}</td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-block px-2 py-0.5 font-mono text-[10px] uppercase ${RISK_LEVEL_STYLE[t.overall_risk_level]}`}
                        >
                          {t.overall_risk_level} ({t.overall_risk_score})
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono font-bold text-black tabular-nums">
                        {t.pending_reviews_count}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap font-mono text-[11px] text-slate-600">
                        {formatTimestamp(t.created_at)}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => onOpenTender(t.tender_id, t.filename)}
                          className="td-btn-outline inline-flex items-center gap-1 px-2.5 py-1.5 text-[11px] uppercase"
                        >
                          Open
                          <ArrowRight className="size-3.5" aria-hidden />
                        </button>
                        <button
                          type="button"
                          disabled={deletingId === t.tender_id}
                          onClick={() => void handleDelete(t.tender_id, t.filename)}
                          aria-label={`Delete ${t.filename}`}
                          className="ml-2 inline-flex items-center border-2 border-black bg-white p-1.5 text-black hover:bg-[#ff3b5c] hover:text-white disabled:opacity-50"
                        >
                          <Trash2 className="size-4" aria-hidden />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </main>
  )
}
