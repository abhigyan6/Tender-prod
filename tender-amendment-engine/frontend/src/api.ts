import {
  deleteDemoTender,
  getDemoAuditEvents,
  getDemoChecklistState,
  getDemoDashboardSummary,
  getDemoDependencyGraph,
  getDemoExecutiveReport,
  getDemoTenderVersions,
  getWorkspace,
  listDemoTenders,
  reviewDemoChecklistItem,
  saveDemoChecklist,
  syncWorkspacesFromCloud,
} from './lib/demoStore'
import type {
  AmendmentAnalysisResponse,
  AuditEventRecord,
  BidRiskSummary,
  ChecklistItem,
  ChecklistStateResponse,
  ChecklistStatus,
  ClauseVersionEntry,
  ConsolidatedRequirement,
  DependencyGraphResponse,
  EvaluationReport,
  ExecutiveReportResponse,
  PlatformDashboardSummary,
  TenderClause,
  TenderIngestResponse,
  TenderSummaryItem,
  TenderVersionHistoryResponse,
  TenderVersionRecord,
} from './types'

const BASE = '/api'
export const isDemo = import.meta.env.VITE_DEMO === 'true'

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function readDetail(body: unknown): string | null {
  if (!body || typeof body !== 'object' || !('detail' in body)) return null
  const { detail } = body as { detail: unknown }
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d && typeof d === 'object' && 'msg' in d ? String(d.msg) : ''))
      .filter(Boolean)
      .join('; ')
  }
  return null
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, init)
  } catch {
    throw new ApiError('The checking service could not be reached.', 0)
  }

  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = readDetail(body)
    throw new ApiError(
      detail ?? (response.status >= 500 ? 'The checking service is not responding.' : `Request failed (${response.status}).`),
      response.status,
    )
  }

  return (await response.json()) as T
}

function pdfForm(file: File): FormData {
  const form = new FormData()
  form.append('file', file, file.name)
  return form
}

export interface HealthInfo {
  status: string
  ocr?: Record<string, boolean>
  dense_embeddings?: { available: boolean; engine: string }
  llm?: { available: boolean; provider: string }
  shared_db?: { configured: boolean; provider: string }
}

export async function getHealthInfo(signal?: AbortSignal): Promise<HealthInfo> {
  const response = await fetch(isDemo ? `${BASE}/compare` : `${BASE}/health`, { signal, cache: 'no-store' })
  if (!response.ok) throw new ApiError('Health check failed.', response.status)
  return (await response.json()) as HealthInfo
}

export async function checkHealth(signal?: AbortSignal): Promise<boolean> {
  try {
    const body = await getHealthInfo(signal)
    return body.status === 'ok'
  } catch {
    return false
  }
}

function uploadWithProgress<T>(
  path: string,
  form: FormData,
  onUploadProgress?: (percent: number) => void,
): Promise<T> {
  if (!onUploadProgress) {
    return request<T>(path, { method: 'POST', body: form })
  }

  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${BASE}${path}`)

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        onUploadProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)))
      }
    }

    xhr.onerror = () => {
      reject(new ApiError('The checking service could not be reached.', 0))
    }

    xhr.onload = () => {
      let body: unknown = null
      try {
        body = JSON.parse(xhr.responseText)
      } catch {
        body = null
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(body as T)
        return
      }
      const detail = readDetail(body)
      reject(
        new ApiError(
          detail ??
            (xhr.status >= 500
              ? 'The checking service is not responding.'
              : `Request failed (${xhr.status}).`),
          xhr.status,
        ),
      )
    }

    xhr.send(form)
  })
}

export function ingestTender(
  file: File,
  onUploadProgress?: (percent: number) => void,
): Promise<TenderIngestResponse> {
  return uploadWithProgress('/tender/ingest', pdfForm(file), onUploadProgress)
}

export function analyzeAmendment(
  tenderId: string,
  file: File,
  onUploadProgress?: (percent: number) => void,
): Promise<AmendmentAnalysisResponse> {
  return uploadWithProgress(
    `/amendment/analyze/${encodeURIComponent(tenderId)}?use_dense_model=true`,
    pdfForm(file),
    onUploadProgress,
  )
}

export async function getChecklist(tenderId: string, signal?: AbortSignal): Promise<ChecklistStateResponse> {
  if (isDemo) {
    if (!getWorkspace(tenderId)) await syncWorkspacesFromCloud()
    return getDemoChecklistState(tenderId)
  }
  return request(`/checklist/${encodeURIComponent(tenderId)}`, { signal })
}

export async function saveChecklist(tenderId: string, items: ChecklistItem[]): Promise<ChecklistItem[]> {
  if (isDemo) return saveDemoChecklist(tenderId, items)
  return request(`/checklist/${encodeURIComponent(tenderId)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(items),
  })
}

export async function getReport(tenderId: string, signal?: AbortSignal): Promise<ExecutiveReportResponse> {
  if (isDemo) return getDemoExecutiveReport(tenderId)
  return request(`/report/${encodeURIComponent(tenderId)}`, { signal })
}

export function getBidRisk(
  tenderId: string,
  filters?: { category?: string; level?: string },
  signal?: AbortSignal,
): Promise<BidRiskSummary> {
  const params = new URLSearchParams()
  if (filters?.category) params.set('category', filters.category)
  if (filters?.level) params.set('level', filters.level)
  const qs = params.toString()
  return request(`/risk/${encodeURIComponent(tenderId)}${qs ? `?${qs}` : ''}`, { signal })
}

export async function getTenderVersions(
  tenderId: string,
  signal?: AbortSignal,
): Promise<TenderVersionHistoryResponse> {
  if (isDemo) return getDemoTenderVersions(tenderId)
  return request(`/tenders/${encodeURIComponent(tenderId)}/versions`, { signal })
}

export function getEffectiveRequirements(
  tenderId: string,
  status?: string,
  signal?: AbortSignal,
): Promise<ConsolidatedRequirement[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : ''
  return request(`/tenders/${encodeURIComponent(tenderId)}/effective${qs}`, { signal })
}

export async function getDependencyGraph(
  tenderId: string,
  rebuild = false,
  signal?: AbortSignal,
): Promise<DependencyGraphResponse> {
  if (isDemo) return getDemoDependencyGraph(tenderId)
  const qs = rebuild ? '?rebuild=true' : ''
  return request(`/tenders/${encodeURIComponent(tenderId)}/graph${qs}`, { signal })
}

export async function reviewChecklistItem(
  tenderId: string,
  itemId: string,
  payload: { status: ChecklistStatus; reviewer_name: string; reviewer_note?: string },
): Promise<ChecklistItem> {
  if (isDemo) return reviewDemoChecklistItem(tenderId, itemId, payload)
  return request(`/checklist/${encodeURIComponent(tenderId)}/items/${encodeURIComponent(itemId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export async function getAuditEvents(
  tenderId: string,
  signal?: AbortSignal,
): Promise<AuditEventRecord[]> {
  if (isDemo) return getDemoAuditEvents(tenderId)
  return request(`/audit/${encodeURIComponent(tenderId)}`, { signal })
}

export async function getLatestEvaluation(signal?: AbortSignal): Promise<EvaluationReport> {
  if (isDemo) {
    const res = await fetch('/eval/latest_eval.json', { signal, cache: 'no-store' })
    if (!res.ok) throw new ApiError('Evaluation report not found.', res.status)
    return (await res.json()) as EvaluationReport
  }
  return request('/eval/latest', { signal })
}

export async function getDashboardSummary(signal?: AbortSignal): Promise<PlatformDashboardSummary> {
  if (isDemo) {
    await syncWorkspacesFromCloud()
    return getDemoDashboardSummary()
  }
  return request('/dashboard/summary', { signal })
}

export async function listTenders(signal?: AbortSignal): Promise<TenderSummaryItem[]> {
  if (isDemo) {
    await syncWorkspacesFromCloud()
    return listDemoTenders()
  }
  return request('/tenders', { signal })
}

export async function deleteTender(tenderId: string): Promise<{ deleted: boolean; tender_id: string }> {
  if (isDemo) return deleteDemoTender(tenderId)
  return request(`/tenders/${encodeURIComponent(tenderId)}`, { method: 'DELETE' })
}

export async function downloadCompliancePdf(tenderId: string): Promise<Blob> {
  let response: Response
  try {
    if (isDemo) {
      const ws = getWorkspace(tenderId)
      if (!ws) throw new ApiError('Tender workspace not found in browser storage.', 404)
      response = await fetch(`${BASE}/report`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          tender_id: ws.tenderId,
          filename: ws.tenderName,
          total_clauses: ws.clauses.length,
          impacts: ws.impacts,
          checklist: ws.checklist,
          risk_summary: ws.riskSummary ?? null,
          version_history: ws.versionHistory ?? null,
          dependency_graph: ws.dependencyGraph ?? null,
          audit_events: ws.auditEvents ?? [],
        }),
        cache: 'no-store',
      })
    } else {
      response = await fetch(`${BASE}/report/${encodeURIComponent(tenderId)}/pdf`, {
        cache: 'no-store',
      })
    }
  } catch (err) {
    if (err instanceof ApiError) throw err
    throw new ApiError('The reporting service could not be reached.', 0)
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = readDetail(body)
    throw new ApiError(detail ?? `Failed to generate PDF report (${response.status}).`, response.status)
  }
  return response.blob()
}

export function compareFiles<T>(
  tender: File,
  amendment: File,
  onUploadProgress?: (percent: number) => void,
): Promise<T> {
  const body = new FormData()
  body.append('tender', tender)
  body.append('amendment', amendment)
  return uploadWithProgress<T>('/compare', body, onUploadProgress)
}

export function compareChainedAmendment<T>(
  payload: {
    tenderId: string
    tenderName: string
    amendment: File
    clauses: TenderClause[]
    checklist: ChecklistItem[]
    impacts: unknown[]
    versions: TenderVersionRecord[]
    entries: ClauseVersionEntry[]
  },
  onUploadProgress?: (percent: number) => void,
): Promise<T> {
  const body = new FormData()
  body.append('amendment', payload.amendment)
  body.append('tender_id', payload.tenderId)
  body.append('tender_name', payload.tenderName)
  body.append('original_clauses_json', JSON.stringify(payload.clauses))
  body.append('prior_checklist_json', JSON.stringify(payload.checklist))
  body.append('prior_impacts_json', JSON.stringify(payload.impacts))
  body.append('prior_versions_json', JSON.stringify(payload.versions))
  body.append('prior_entries_json', JSON.stringify(payload.entries))
  return uploadWithProgress<T>('/compare', body, onUploadProgress)
}
