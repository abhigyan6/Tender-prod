import { useState } from 'react'
import { AlertCircle, CheckCircle2, Download, FileSpreadsheet, FileText, LoaderCircle, Printer } from 'lucide-react'
import { downloadCompliancePdf } from '../api'
import { exportChecklistCsv } from '../lib/csv'
import type {
  AmendmentImpact,
  AuditEventRecord,
  BidRiskSummary,
  ChecklistItem,
  TenderVersionHistoryResponse,
} from '../types'
import { formatTimestamp } from '../lib/display'
import { ProvenanceBadge } from './Badges'

export function ReportPreviewView({
  tenderId,
  tenderName,
  totalClauses,
  impacts,
  checklist,
  riskSummary,
  versionHistory,
  auditEvents,
}: {
  tenderId: string
  tenderName: string
  totalClauses: number
  impacts: AmendmentImpact[]
  checklist: ChecklistItem[]
  riskSummary?: BidRiskSummary | null
  versionHistory?: TenderVersionHistoryResponse | null
  auditEvents?: AuditEventRecord[]
}) {
  const [status, setStatus] = useState<'idle' | 'generating' | 'success' | 'error'>('idle')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const humanVerified = checklist.filter((i) => i.verification_source === 'HUMAN_VERIFIED' && i.status === 'VERIFIED').length
  const aiOnly = checklist.filter((i) => i.verification_source !== 'HUMAN_VERIFIED').length
  const pendingHuman = impacts.filter((i) => i.needs_human_review)

  async function handleDownloadPdf() {
    setStatus('generating')
    setErrorMsg(null)
    try {
      const blob = await downloadCompliancePdf(tenderId)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `compliance_report_${tenderId}.pdf`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      setStatus('success')
    } catch (err) {
      setStatus('error')
      setErrorMsg(err instanceof Error ? err.message : 'PDF generation failed.')
    }
  }

  return (
    <div className="space-y-6">
      {/* Action Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5">
        <div>
          <h2 className="inline-flex items-center gap-2 text-lg font-semibold text-slate-900">
            <FileText className="size-5 text-teal-700" aria-hidden />
            Evidence-Grounded Compliance Report
          </h2>
          <p className="mt-1 text-xs text-slate-600">
            Generated strictly from stored analysis data. Clearly separates AI-generated analysis from human-verified compliance.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={checklist.length === 0}
            onClick={() => exportChecklistCsv({ tenderId, tenderName, checklist, impacts })}
            className="td-btn-outline inline-flex items-center gap-2 px-4 py-2.5 text-xs uppercase disabled:opacity-50"
          >
            <FileSpreadsheet className="size-4" aria-hidden />
            Export Checklist CSV
          </button>
          <button
            type="button"
            disabled={status === 'generating'}
            onClick={() => void handleDownloadPdf()}
            className="td-btn-primary inline-flex items-center gap-2 px-4 py-2.5 text-xs uppercase disabled:opacity-60"
          >
            {status === 'generating' ? (
              <LoaderCircle className="size-4 animate-spin" aria-hidden />
            ) : (
              <Download className="size-4" aria-hidden />
            )}
            {status === 'generating' ? 'Generating PDF…' : 'Download PDF Report'}
          </button>
          <button
            type="button"
            onClick={() => window.print()}
            className="td-btn-outline inline-flex items-center gap-2 px-4 py-2.5 text-xs uppercase"
          >
            <Printer className="size-4" aria-hidden />
            Print
          </button>
        </div>
      </div>

      {status === 'success' && (
        <p role="status" className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800">
          <CheckCircle2 className="size-4" aria-hidden />
          PDF compliance report downloaded successfully.
        </p>
      )}
      {status === 'error' && errorMsg && (
        <p role="alert" className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-xs font-medium text-red-800">
          <AlertCircle className="size-4" aria-hidden />
          {errorMsg}
        </p>
      )}

      {/* Provenance Summary */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-[11px] font-medium text-slate-500">Tender Clauses</p>
          <p className="mt-1 text-xl font-bold tabular-nums text-slate-900">{totalClauses}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-[11px] font-medium text-slate-500">Risk Score</p>
          <p className="mt-1 text-xl font-bold tabular-nums text-slate-900">
            {riskSummary ? `${riskSummary.overall_score}/100` : '—'}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-[11px] font-medium text-slate-500">AI-Generated Items</p>
          <p className="mt-1 text-xl font-bold tabular-nums text-slate-900">{aiOnly}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-[11px] font-medium text-emerald-700">Human-Verified Items</p>
          <p className="mt-1 text-xl font-bold tabular-nums text-emerald-800">{humanVerified}</p>
        </div>
      </div>

      {/* Report Preview Body */}
      <div className="space-y-5 rounded-xl border border-slate-200 bg-white p-6 text-xs">
        <section>
          <h3 className="text-sm font-semibold text-teal-800">1. Tender Overview &amp; Executive Summary</h3>
          <p className="mt-1.5 text-slate-700">
            <strong>Document:</strong> {tenderName} · <strong>Tender ID:</strong> {tenderId} ·{' '}
            <strong>Versions:</strong> {versionHistory?.total_versions ?? 1} ·{' '}
            <strong>Detected Changes:</strong> {impacts.length} ·{' '}
            <strong>Pending Human Review:</strong> {pendingHuman.length}
          </p>
          {riskSummary && <p className="mt-1.5 text-slate-600">{riskSummary.scoring_explanation}</p>}
        </section>

        {riskSummary && (
          <section className="grid gap-3 border-t border-slate-100 pt-4 md:grid-cols-3">
            <div>
              <h4 className="font-semibold text-slate-900">Eligibility Impact</h4>
              <p className="mt-1 text-slate-600">{riskSummary.eligibility_impact_summary}</p>
            </div>
            <div>
              <h4 className="font-semibold text-slate-900">Financial Impact</h4>
              <p className="mt-1 text-slate-600">{riskSummary.financial_impact_summary}</p>
            </div>
            <div>
              <h4 className="font-semibold text-slate-900">Technical Impact</h4>
              <p className="mt-1 text-slate-600">{riskSummary.technical_impact_summary}</p>
            </div>
          </section>
        )}

        <section className="border-t border-slate-100 pt-4">
          <h3 className="mb-2 text-sm font-semibold text-teal-800">2. Amendment &amp; Version History</h3>
          {!versionHistory || versionHistory.versions.length === 0 ? (
            <p className="text-slate-500">No corrigendum versions recorded yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-600">
                    <th className="py-1.5 pr-3 font-semibold">Version</th>
                    <th className="py-1.5 pr-3 font-semibold">File</th>
                    <th className="py-1.5 pr-3 font-semibold">Amendment Date</th>
                    <th className="py-1.5 pr-3 font-semibold">Status</th>
                    <th className="py-1.5 font-semibold">Changes</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {versionHistory.versions.map((v) => (
                    <tr key={v.version_id}>
                      <td className="py-1.5 pr-3 font-semibold text-slate-800">{v.version_label}</td>
                      <td className="py-1.5 pr-3 text-slate-700">{v.filename}</td>
                      <td className="py-1.5 pr-3 text-slate-700">{v.amendment_date || 'Missing / Undated'}</td>
                      <td className="py-1.5 pr-3 text-slate-700">{v.processing_status}</td>
                      <td className="py-1.5 tabular-nums text-slate-800">{v.changes_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="border-t border-slate-100 pt-4">
          <h3 className="mb-2 text-sm font-semibold text-teal-800">
            3. Compliance Action Checklist ({checklist.length})
          </h3>
          {checklist.length === 0 ? (
            <p className="text-slate-500">No checklist items available.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-600">
                    <th className="py-1.5 pr-3 font-semibold">Item</th>
                    <th className="py-1.5 pr-3 font-semibold">Status</th>
                    <th className="py-1.5 pr-3 font-semibold">Provenance</th>
                    <th className="py-1.5 font-semibold">Reviewer / Note</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {checklist.map((item) => (
                    <tr key={item.item_id} className="align-top">
                      <td className="py-1.5 pr-3 text-slate-800">
                        <strong>{item.item_id}</strong>: {item.title}
                      </td>
                      <td className="py-1.5 pr-3 font-semibold text-slate-800">{item.status}</td>
                      <td className="py-1.5 pr-3">
                        <ProvenanceBadge source={item.verification_source} />
                      </td>
                      <td className="py-1.5 text-slate-600">
                        {item.reviewer_name ? (
                          <>
                            <strong className="text-slate-800">{item.reviewer_name}</strong>
                            {item.last_reviewed_at ? ` (${formatTimestamp(item.last_reviewed_at)})` : ''}
                            {item.reviewer_note ? ` — ${item.reviewer_note}` : ''}
                          </>
                        ) : (
                          'Pending human verification'
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="border-t border-slate-100 pt-4">
          <h3 className="mb-2 text-sm font-semibold text-teal-800">
            4. Human Review Requirements ({pendingHuman.length})
          </h3>
          {pendingHuman.length === 0 ? (
            <p className="text-slate-500">
              No automated review flags open; final human verification of PENDING checklist items is still required.
            </p>
          ) : (
            <ul className="space-y-1.5 text-[11px] text-slate-700">
              {pendingHuman.map((imp, idx) => (
                <li key={imp.change_id || idx} className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-amber-900">
                  <strong>{imp.original_clause_ref.clause_id}</strong>:{' '}
                  {imp.review_reason || 'Requires human confirmation against source documents.'}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="border-t border-slate-100 pt-4">
          <h3 className="mb-2 text-sm font-semibold text-teal-800">5. Source Evidence &amp; Page References</h3>
          {impacts.length === 0 ? (
            <p className="text-slate-500">No amendment changes recorded.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-600">
                    <th className="py-2 pr-3 font-semibold">Original Reference &amp; Excerpt</th>
                    <th className="py-2 pr-3 font-semibold">Amendment Reference &amp; Excerpt</th>
                    <th className="py-2 pr-3 font-semibold">Verified</th>
                    <th className="py-2 font-semibold">Provenance</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {impacts.map((imp, i) => {
                    const ev = imp.evidence_details
                    return (
                      <tr key={imp.change_id || i} className="align-top">
                        <td className="py-2 pr-3 text-slate-700">
                          <strong>{ev?.original_document_name || tenderName}</strong>
                          <br />
                          Clause: {ev?.original_clause_number || imp.original_clause_ref.clause_id} · p.
                          {ev?.original_page_number ?? imp.original_clause_ref.page_number}
                          <p className="mt-1 text-slate-500 italic">
                            “{ev?.original_excerpt || imp.original_clause_ref.excerpt}”
                          </p>
                        </td>
                        <td className="py-2 pr-3 text-slate-700">
                          <strong>{ev?.amendment_document_name || 'Corrigendum'}</strong>
                          <br />
                          Clause: {ev?.amendment_clause_number || imp.amendment_ref.amendment_id} · p.
                          {ev?.amendment_page_number ?? imp.amendment_ref.page_number}
                          <p className="mt-1 text-slate-500 italic">
                            “{ev?.amendment_excerpt || imp.amendment_ref.excerpt}”
                          </p>
                        </td>
                        <td className="py-2 pr-3 font-medium text-slate-800">
                          {imp.evidence_verified ? 'Yes' : 'Partial / No'}
                        </td>
                        <td className="py-2">
                          <ProvenanceBadge source={imp.verification_source} />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="border-t border-slate-100 pt-4">
          <h3 className="mb-2 text-sm font-semibold text-teal-800">
            6. Audit History ({auditEvents?.length ?? 0} event{(auditEvents?.length ?? 0) === 1 ? '' : 's'})
          </h3>
          {!auditEvents || auditEvents.length === 0 ? (
            <p className="text-slate-500">
              No audit events recorded yet. Checklist and risk review actions will appear here automatically.
            </p>
          ) : (
            <ol className="space-y-2">
              {auditEvents.slice(0, 20).map((evt) => (
                <li key={evt.event_id} className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                  <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                    <span className="font-semibold text-slate-800">{evt.action}</span>
                    <span>
                      {evt.entity_type}:{evt.entity_id}
                    </span>
                    <ProvenanceBadge source={evt.verification_source} />
                    <span>by {evt.actor}</span>
                    <span className="ml-auto">{formatTimestamp(evt.timestamp)}</span>
                  </div>
                  {(evt.previous_value || evt.new_value) && (
                    <p className="mt-1 text-slate-700">
                      {evt.previous_value || '—'} → <strong>{evt.new_value || '—'}</strong>
                    </p>
                  )}
                  {evt.note && <p className="mt-0.5 text-slate-600">{evt.note}</p>}
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
    </div>
  )
}
