import { useEffect, useMemo, useState } from 'react'
import { ArrowRight, CheckCircle2, ClipboardCheck, LoaderCircle, MessageSquareText } from 'lucide-react'
import { getChecklist, listTenders, reviewChecklistItem } from '../api'
import type { ChecklistItem, ChecklistStatus } from '../types'
import { STATUS_LABEL, needsAttention } from '../lib/display'
import { ProvenanceBadge, StatusPill } from './Badges'

interface QueueRow {
  tenderId: string
  tenderName: string
  item: ChecklistItem
}

export function ReviewQueueView({
  defaultReviewerName,
  onOpenTender,
  onQueueChanged,
}: {
  defaultReviewerName: string
  onOpenTender: (tenderId: string, filename: string) => void
  onQueueChanged: () => void
}) {
  const [rows, setRows] = useState<QueueRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [statusFilter, setStatusFilter] = useState<'ALL' | ChecklistStatus>('ALL')
  const [activeKey, setActiveKey] = useState<string | null>(null)
  const [reviewerName, setReviewerName] = useState(defaultReviewerName)
  const [reviewerNote, setReviewerNote] = useState('')
  const [decisionStatus, setDecisionStatus] = useState<ChecklistStatus>('VERIFIED')
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    listTenders(controller.signal)
      .then(async (tenders) => {
        const loaded = await Promise.all(
          tenders.map(async (t) => {
            try {
              const state = await getChecklist(t.tender_id, controller.signal)
              return state.checklist
                .filter(needsAttention)
                .map((item) => ({ tenderId: t.tender_id, tenderName: t.filename, item }))
            } catch {
              return []
            }
          }),
        )
        if (!controller.signal.aborted) {
          setRows(loaded.flat())
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Could not load human review queue.')
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [])

  const filtered = useMemo(() => {
    if (statusFilter === 'ALL') return rows
    return rows.filter((r) => r.item.status === statusFilter)
  }, [rows, statusFilter])

  async function submitDecision(row: QueueRow) {
    if (!reviewerName.trim()) {
      setError('A named human reviewer is required to save a compliance decision.')
      return
    }
    setSaving(true)
    setError(null)
    setFeedback('')
    try {
      const updated = await reviewChecklistItem(row.tenderId, row.item.item_id, {
        status: decisionStatus,
        reviewer_name: reviewerName.trim(),
        reviewer_note: reviewerNote.trim() || undefined,
      })
      setRows((prev) =>
        needsAttention(updated)
          ? prev.map((r) =>
              r.tenderId === row.tenderId && r.item.item_id === row.item.item_id
                ? { ...r, item: updated }
                : r,
            )
          : prev.filter((r) => !(r.tenderId === row.tenderId && r.item.item_id === row.item.item_id)),
      )
      setActiveKey(null)
      setReviewerNote('')
      setFeedback(`Saved ${STATUS_LABEL[decisionStatus]} by ${reviewerName.trim()} for ${row.item.item_id}.`)
      onQueueChanged()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save human review decision.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 px-4 pt-8 pb-16 sm:px-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="td-tag-yellow">Human-in-the-Loop</span>
          <h1 className="display-title mt-3">Human Review Queue</h1>
          <p className="mt-1.5 max-w-2xl text-sm font-medium text-slate-700">
            All checklist items awaiting verification, clarification, or re-review across your stored tenders. Automated
            AI outputs never mark items as <strong>VERIFIED</strong>.
          </p>
        </div>
        <select
          aria-label="Filter queue by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as 'ALL' | ChecklistStatus)}
          className="border-2 border-black bg-white px-3 py-2 font-mono text-xs font-bold text-black uppercase"
        >
          <option value="ALL">All Pending ({rows.length})</option>
          <option value="NEEDS_REREVIEW">Needs Re-Review</option>
          <option value="NEEDS_CLARIFICATION">Needs Clarification</option>
          <option value="IN_REVIEW">In Review</option>
          <option value="PENDING">Pending</option>
          <option value="REJECTED">Rejected</option>
        </select>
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
          Loading pending review items…
        </div>
      ) : filtered.length === 0 ? (
        <div className="td-card bg-[#d9fcef] p-10 text-center">
          <CheckCircle2 className="mx-auto size-10 text-black" aria-hidden />
          <h2 className="font-display mt-3 text-xl text-black uppercase">Queue Clear</h2>
          <p className="mt-1 text-sm text-slate-800">No items currently require human review under this filter.</p>
        </div>
      ) : (
        <ul className="space-y-4">
          {filtered.map((row) => {
            const key = `${row.tenderId}:${row.item.item_id}`
            const open = activeKey === key
            const lastAudit = row.item.audit_trail.at(-1)
            return (
              <li key={key} className="td-card p-5">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="min-w-0 flex-1 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusPill item={row.item} />
                      <ProvenanceBadge source={row.item.verification_source} />
                      <span className="border-[1.5px] border-black bg-[#f6f6f4] px-2 py-0.5 font-mono text-[10px] font-bold text-black uppercase">
                        {row.item.item_id}
                      </span>
                      <button
                        type="button"
                        onClick={() => onOpenTender(row.tenderId, row.tenderName)}
                        className="inline-flex items-center gap-1 font-mono text-[11px] font-bold text-black underline decoration-[#ff5ca8] decoration-2 underline-offset-2 hover:bg-[#fff0f7]"
                      >
                        {row.tenderName}
                        <ArrowRight className="size-3" aria-hidden />
                      </button>
                    </div>
                    <h3 className="text-base font-bold text-black">{row.item.title}</h3>
                    <p className="text-xs leading-relaxed text-slate-700">
                      {lastAudit?.delta_summary || row.item.description}
                    </p>
                    {lastAudit?.review_reason && (
                      <p className="border-2 border-black bg-[#fff8cc] px-3 py-1.5 text-xs font-medium text-black">
                        <strong>Reason for review:</strong> {lastAudit.review_reason}
                      </p>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      setActiveKey(open ? null : key)
                      setDecisionStatus('VERIFIED')
                      setReviewerNote(row.item.reviewer_note || '')
                    }}
                    className="td-btn-primary inline-flex shrink-0 items-center gap-1.5 px-3.5 py-2 text-xs uppercase"
                  >
                    <MessageSquareText className="size-3.5" aria-hidden />
                    {open ? 'Cancel' : 'Review'}
                  </button>
                </div>

                {open && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault()
                      void submitDecision(row)
                    }}
                    className="mt-4 space-y-3 border-t-2 border-black bg-[#f6f6f4] p-4"
                  >
                    <div className="grid gap-3 sm:grid-cols-2">
                      <label className="block text-xs">
                        <span className="mb-1 block font-mono font-bold text-black uppercase">Decision</span>
                        <select
                          value={decisionStatus}
                          onChange={(e) => setDecisionStatus(e.target.value as ChecklistStatus)}
                          className="w-full border-2 border-black bg-white px-2.5 py-2 text-xs font-bold text-black"
                        >
                          <option value="VERIFIED">Approve (VERIFIED)</option>
                          <option value="IN_REVIEW">Mark In Review</option>
                          <option value="NEEDS_CLARIFICATION">Needs Clarification</option>
                          <option value="REJECTED">Dismiss / Reject</option>
                        </select>
                      </label>
                      <label className="block text-xs">
                        <span className="mb-1 block font-mono font-bold text-black uppercase">
                          Reviewer Name (Required)
                        </span>
                        <input
                          type="text"
                          required
                          placeholder="e.g. Harsh Gupta"
                          value={reviewerName}
                          onChange={(e) => setReviewerName(e.target.value)}
                          className="w-full border-2 border-black bg-white px-2.5 py-2 text-xs font-medium text-black"
                        />
                      </label>
                    </div>
                    <label className="block text-xs">
                      <span className="mb-1 block font-mono font-bold text-black uppercase">Reviewer Note</span>
                      <textarea
                        rows={2}
                        placeholder="Record evidence checked or clarification needed…"
                        value={reviewerNote}
                        onChange={(e) => setReviewerNote(e.target.value)}
                        className="w-full border-2 border-black bg-white px-2.5 py-2 text-xs font-medium text-black"
                      />
                    </label>
                    <button
                      type="submit"
                      disabled={saving || !reviewerName.trim()}
                      className="td-btn-mint inline-flex items-center gap-2 px-4 py-2 text-xs uppercase disabled:opacity-50"
                    >
                      {saving ? (
                        <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
                      ) : (
                        <ClipboardCheck className="size-3.5" aria-hidden />
                      )}
                      Save Human Decision
                    </button>
                  </form>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </main>
  )
}
