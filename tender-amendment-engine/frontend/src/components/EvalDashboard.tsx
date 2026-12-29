import { useEffect, useState } from 'react'
import { AlertTriangle, BarChart3, CheckCircle2, LoaderCircle, ShieldCheck, XCircle } from 'lucide-react'
import { getLatestEvaluation } from '../api'
import type { ConfusionMatrixData, EvaluationReport } from '../types'
import { formatTimestamp } from '../lib/display'

function pct(v: number): string {
  return `${(v * 100).toFixed(1)}%`
}

function ConfusionMatrixTable({ title, data }: { title: string; data: ConfusionMatrixData }) {
  if (data.labels.length === 0) return null
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h3 className="mb-3 text-sm font-semibold text-slate-900">{title}</h3>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[11px]">
          <thead>
            <tr>
              <th className="border border-slate-200 bg-slate-100 px-2 py-1.5 text-left text-slate-600">
                Gold ↓ / Pred →
              </th>
              {data.labels.map((lbl) => (
                <th key={lbl} className="border border-slate-200 bg-slate-100 px-2 py-1.5 text-center font-semibold text-slate-700">
                  {lbl.replace(/_/g, ' ')}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.labels.map((rowLbl, rIdx) => (
              <tr key={rowLbl}>
                <th className="border border-slate-200 bg-slate-50 px-2 py-1.5 text-left font-semibold text-slate-800">
                  {rowLbl.replace(/_/g, ' ')}
                </th>
                {data.matrix[rIdx]?.map((val, cIdx) => {
                  const diag = rIdx === cIdx
                  const cls =
                    val === 0
                      ? 'text-slate-400'
                      : diag
                        ? 'bg-emerald-50 font-bold text-emerald-800'
                        : 'bg-red-50 font-bold text-red-800'
                  return (
                    <td key={cIdx} className={`border border-slate-200 px-2 py-1.5 text-center tabular-nums ${cls}`}>
                      {val}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export function EvalDashboard() {
  const [report, setReport] = useState<EvaluationReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getLatestEvaluation(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setReport(data)
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Could not load evaluation report.')
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [])

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white py-14 text-sm text-slate-500">
        <LoaderCircle className="size-5 animate-spin text-teal-600" aria-hidden />
        Loading latest evaluation report…
      </div>
    )
  }

  if (error || !report) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-700">
        <p className="font-semibold text-slate-900">No evaluation report available</p>
        <p className="mt-1 text-slate-600">{error}</p>
        <pre className="mt-3 overflow-x-auto rounded-lg bg-slate-50 p-3 font-mono text-xs text-slate-800">
          python -m eval.run_eval --dataset eval/datasets/synthetic_benchmark.jsonl --split test --output-dir eval/reports
        </pre>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {/* Synthetic disclaimer banner */}
      {report.contains_synthetic_data && (
        <div className="flex gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" aria-hidden />
          <div>
            <p className="font-semibold">Synthetic Benchmark — Not Real-World Accuracy</p>
            <p className="mt-0.5">{report.accuracy_disclaimer}</p>
          </div>
        </div>
      )}

      {/* Header Metadata */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 text-xs">
        <div className="space-y-0.5">
          <h2 className="inline-flex items-center gap-2 text-base font-semibold text-slate-900">
            <BarChart3 className="size-4 text-teal-700" aria-hidden />
            AI Evaluation &amp; Benchmarking Report
          </h2>
          <p className="text-slate-600">
            Split: <strong>{report.split_evaluated}</strong> ({report.dataset_size}/{report.total_dataset_samples}{' '}
            samples) · Synthetic: <strong>{report.synthetic_count}</strong> · Real:{' '}
            <strong>{report.real_count}</strong> · Generated {formatTimestamp(report.generated_at)}
          </p>
        </div>
        <span
          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-semibold ${
            report.leakage_check.passed
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
              : 'border-red-200 bg-red-50 text-red-800'
          }`}
        >
          {report.leakage_check.passed ? (
            <ShieldCheck className="size-3.5" aria-hidden />
          ) : (
            <XCircle className="size-3.5" aria-hidden />
          )}
          Leakage check: {report.leakage_check.passed ? 'PASS' : 'FAIL'}
        </span>
      </div>

      {/* KPI Metrics */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ['Clause Match Precision', pct(report.clause_match_precision)],
          ['Clause Match Recall', pct(report.clause_match_recall)],
          ['Clause Match F1', pct(report.clause_match_f1)],
          ['False-Negative Rate', pct(report.false_negative_rate)],
          ['Change Class Accuracy', pct(report.change_classification_accuracy)],
          [`Numerical Accuracy (n=${report.numerical_samples_count})`, pct(report.numerical_extraction_accuracy)],
          ['Risk Category Accuracy', pct(report.risk_category_accuracy)],
          ['Risk Level Accuracy', pct(report.risk_level_accuracy)],
        ].map(([label, val]) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-white p-3.5">
            <p className="text-[11px] font-medium text-slate-500">{label}</p>
            <p className="mt-1 text-xl font-bold tabular-nums text-slate-900">{val}</p>
          </div>
        ))}
      </div>

      {/* Retrieval Comparison */}
      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-900">Retrieval Method Comparison</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-600">
                <th className="py-2 pr-3 font-semibold">Method</th>
                <th className="py-2 pr-3 font-semibold">Status</th>
                <th className="py-2 pr-3 font-semibold">Precision</th>
                <th className="py-2 pr-3 font-semibold">Recall</th>
                <th className="py-2 pr-3 font-semibold">F1</th>
                <th className="py-2 pr-3 font-semibold">Top-1</th>
                <th className="py-2 pr-3 font-semibold">Top-3</th>
                <th className="py-2 font-semibold">Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {report.retrieval_comparison.map((m) => (
                <tr key={m.method}>
                  <td className="py-2 pr-3 font-semibold text-slate-900">{m.method}</td>
                  <td className="py-2 pr-3">
                    {m.available ? (
                      <span className="inline-flex items-center gap-1 text-emerald-700">
                        <CheckCircle2 className="size-3.5" aria-hidden /> Ran
                      </span>
                    ) : (
                      <span className="text-slate-500">Unavailable</span>
                    )}
                  </td>
                  <td className="py-2 pr-3 tabular-nums">{m.available ? pct(m.precision) : '—'}</td>
                  <td className="py-2 pr-3 tabular-nums">{m.available ? pct(m.recall) : '—'}</td>
                  <td className="py-2 pr-3 tabular-nums font-semibold">{m.available ? pct(m.f1) : '—'}</td>
                  <td className="py-2 pr-3 tabular-nums">{m.available ? pct(m.top1_accuracy) : '—'}</td>
                  <td className="py-2 pr-3 tabular-nums">{m.available ? pct(m.top3_recall) : '—'}</td>
                  <td className="py-2 text-[11px] text-slate-500">{m.status_note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Confusion Matrices */}
      <div className="grid gap-4 lg:grid-cols-2">
        <ConfusionMatrixTable title="Change Category Confusion Matrix" data={report.change_confusion_matrix} />
        <ConfusionMatrixTable title="Risk Level Confusion Matrix" data={report.risk_level_confusion_matrix} />
      </div>

      {/* Failure Examples */}
      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-900">
          Failure Examples for Debugging ({report.failure_examples.length})
        </h3>
        {report.failure_examples.length === 0 ? (
          <p className="text-xs text-slate-600">No failures recorded on this split.</p>
        ) : (
          <ul className="space-y-2.5 text-xs">
            {report.failure_examples.map((f, idx) => (
              <li key={`${f.sample_id}-${f.stage}-${idx}`} className="rounded-lg border border-red-200 bg-red-50 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono font-semibold text-red-900">{f.sample_id}</span>
                  <span className="rounded border border-red-200 bg-white px-1.5 py-0.5 text-[10px] font-semibold text-red-800">
                    {f.stage}
                  </span>
                  {f.is_synthetic && (
                    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-900">
                      SYNTHETIC
                    </span>
                  )}
                </div>
                <p className="mt-1.5 text-red-900">
                  <strong>Expected:</strong> {f.expected} · <strong>Predicted:</strong> {f.predicted}
                </p>
                <p className="mt-1 text-red-800">{f.reason}</p>
                <p className="mt-1 text-[11px] text-red-700 italic">“{f.amendment_text}”</p>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
