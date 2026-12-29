import type {
  AmendmentImpact,
  AuditEventRecord,
  AuditTrailEntry,
  BidRiskSummary,
  ChecklistItem,
  ChecklistStateResponse,
  ChecklistStatus,
  DependencyGraphResponse,
  DocumentExtractionQuality,
  ExecutiveReportResponse,
  ExtractedTable,
  PlatformDashboardSummary,
  RiskLevel,
  TenderClause,
  TenderSummaryItem,
  TenderVersionHistoryResponse,
} from '../types'

export interface StoredWorkspace {
  tenderId: string
  tenderName: string
  corrigendumName: string | null
  createdAt: string
  clauses: TenderClause[]
  impacts: AmendmentImpact[]
  checklist: ChecklistItem[]
  tenderQuality?: DocumentExtractionQuality | null
  corrigendumQuality?: DocumentExtractionQuality | null
  tenderTables?: ExtractedTable[]
  riskSummary?: BidRiskSummary | null
  versionHistory?: TenderVersionHistoryResponse | null
  dependencyGraph?: DependencyGraphResponse | null
  auditEvents: AuditEventRecord[]
}

const WORKSPACES_KEY = 'tenderdelta:workspaces:v1'
const LEGACY_SESSION_KEY = 'tender-amendment-checker:session'

function safeReadAll(): StoredWorkspace[] {
  try {
    const raw = localStorage.getItem(WORKSPACES_KEY)
    if (raw) {
      const parsed = JSON.parse(raw) as unknown
      if (Array.isArray(parsed)) return parsed as StoredWorkspace[]
    }
  } catch {
    // Ignore storage parse failures
  }

  // Migrate any single comparison sitting in sessionStorage
  try {
    const legacyRaw = sessionStorage.getItem(LEGACY_SESSION_KEY)
    if (legacyRaw) {
      const legacy = JSON.parse(legacyRaw) as Partial<StoredWorkspace>
      if (legacy && typeof legacy.tenderId === 'string' && Array.isArray(legacy.clauses)) {
        const migrated: StoredWorkspace = {
          tenderId: legacy.tenderId,
          tenderName: legacy.tenderName ?? 'Tender.pdf',
          corrigendumName: legacy.corrigendumName ?? null,
          createdAt: legacy.createdAt ?? new Date().toISOString(),
          clauses: legacy.clauses,
          impacts: legacy.impacts ?? [],
          checklist: legacy.checklist ?? [],
          tenderQuality: legacy.tenderQuality ?? null,
          corrigendumQuality: legacy.corrigendumQuality ?? null,
          tenderTables: legacy.tenderTables ?? [],
          riskSummary: legacy.riskSummary ?? null,
          versionHistory: legacy.versionHistory ?? null,
          dependencyGraph: legacy.dependencyGraph ?? null,
          auditEvents: legacy.auditEvents ?? [],
        }
        safeWriteAll([migrated])
        return [migrated]
      }
    }
  } catch {
    // Ignore migration errors
  }

  return []
}

export function safeWriteAll(items: StoredWorkspace[]): void {
  try {
    localStorage.setItem(WORKSPACES_KEY, JSON.stringify(items))
  } catch {
    throw new Error('Browser storage is full. Delete an older tender workspace in My Tenders and try again.')
  }
}

let _cloudSyncPromise: Promise<boolean> | null = null
let _cloudConfigured: boolean | null = null

export function isCloudDbActive(): boolean {
  return _cloudConfigured === true
}

export async function syncWorkspacesFromCloud(force = false): Promise<boolean> {
  if (_cloudSyncPromise && !force) return _cloudSyncPromise
  _cloudSyncPromise = (async () => {
    try {
      const res = await fetch('/api/workspaces', { cache: 'no-store' })
      if (!res.ok) {
        _cloudConfigured = false
        return false
      }
      const data = (await res.json()) as { shared_db?: boolean; workspaces?: StoredWorkspace[] }
      _cloudConfigured = Boolean(data.shared_db)
      if (!data.shared_db || !Array.isArray(data.workspaces)) return false
      safeWriteAll(data.workspaces)
      return true
    } catch {
      _cloudConfigured = false
      return false
    } finally {
      _cloudSyncPromise = null
    }
  })()
  return _cloudSyncPromise
}

function pushWorkspaceToCloud(record: StoredWorkspace): void {
  fetch('/api/workspaces', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      tenderId: record.tenderId,
      tenderName: record.tenderName,
      createdAt: record.createdAt,
      payload: record,
    }),
  }).catch(() => {
    // Keep localStorage copy even if network/cloud sync fails
  })
}

function deleteWorkspaceFromCloud(tenderId: string): void {
  fetch(`/api/workspaces?id=${encodeURIComponent(tenderId)}`, {
    method: 'DELETE',
  }).catch(() => {
    // Ignore transient cloud delete errors
  })
}

function makeEventId(): string {
  return `evt-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`
}

export function saveWorkspace(input: Omit<StoredWorkspace, 'createdAt' | 'auditEvents'> & Partial<Pick<StoredWorkspace, 'createdAt' | 'auditEvents'>>): StoredWorkspace {
  const all = safeReadAll()
  const now = new Date().toISOString()
  const existing = all.find((w) => w.tenderId === input.tenderId)
  const auditEvents: AuditEventRecord[] = input.auditEvents ?? existing?.auditEvents ?? [
    {
      event_id: makeEventId(),
      tender_id: input.tenderId,
      entity_type: 'amendment_report',
      entity_id: input.tenderId,
      action: 'ANALYZED',
      previous_value: null,
      new_value: `${input.impacts.length} change(s)`,
      actor: 'TenderDelta Engine',
      verification_source: 'AI_GENERATED',
      timestamp: now,
      note: input.corrigendumName
        ? `Analyzed ${input.tenderName} against ${input.corrigendumName}.`
        : `Ingested ${input.tenderName}.`,
    },
  ]
  const record: StoredWorkspace = {
    ...input,
    createdAt: input.createdAt ?? existing?.createdAt ?? now,
    auditEvents,
  }
  const next = [record, ...all.filter((w) => w.tenderId !== input.tenderId)]
  safeWriteAll(next)
  pushWorkspaceToCloud(record)
  return record
}

export function getWorkspace(tenderId: string): StoredWorkspace | null {
  return safeReadAll().find((w) => w.tenderId === tenderId) ?? null
}

function toSummaryItem(w: StoredWorkspace): TenderSummaryItem {
  const pendingCount = w.checklist.filter((i) => i.status !== 'VERIFIED' || i.needs_human_review).length
  const corrigendaCount = w.versionHistory
    ? w.versionHistory.versions.filter((v) => v.doc_role === 'amendment').length
    : w.corrigendumName
      ? 1
      : 0
  const versionsCount = w.versionHistory
    ? w.versionHistory.total_versions
    : corrigendaCount > 0
      ? corrigendaCount + 1
      : 1
  return {
    tender_id: w.tenderId,
    filename: w.tenderName,
    created_at: w.createdAt,
    clause_count: w.clauses.length,
    versions_count: versionsCount,
    corrigenda_count: corrigendaCount,
    reports_count: corrigendaCount,
    changes_count: w.impacts.length,
    high_risk_count: w.riskSummary?.critical_high_count ?? 0,
    pending_reviews_count: pendingCount,
    pending_risk_reviews_count: w.riskSummary?.pending_human_reviews ?? 0,
    overall_risk_score: w.riskSummary?.overall_score ?? 0,
    overall_risk_level: w.riskSummary?.overall_level ?? 'LOW',
    processing_status: w.impacts.length > 0 || corrigendaCount > 0 ? 'ANALYZED' : 'INGESTED',
  }
}

export function listDemoTenders(): TenderSummaryItem[] {
  return safeReadAll()
    .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
    .map(toSummaryItem)
}

export function deleteDemoTender(tenderId: string): { deleted: boolean; tender_id: string } {
  const all = safeReadAll()
  const next = all.filter((w) => w.tenderId !== tenderId)
  safeWriteAll(next)
  deleteWorkspaceFromCloud(tenderId)
  return { deleted: next.length < all.length, tender_id: tenderId }
}

export function getDemoDashboardSummary(): PlatformDashboardSummary {
  const all = safeReadAll()
  const risk_distribution: Record<RiskLevel, number> = {
    CRITICAL: 0,
    HIGH: 0,
    MEDIUM: 0,
    LOW: 0,
  }
  let amendments_analyzed = 0
  let detected_changes = 0
  let high_risk_changes = 0
  let pending_reviews = 0
  const recent_activity: AuditEventRecord[] = []

  for (const w of all) {
    amendments_analyzed += w.versionHistory
      ? w.versionHistory.versions.filter((v) => v.doc_role === 'amendment').length
      : w.corrigendumName
        ? 1
        : 0
    detected_changes += w.impacts.length
    pending_reviews += w.checklist.filter((i) => i.status !== 'VERIFIED' || i.needs_human_review).length
    if (w.riskSummary) {
      for (const lvl of ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as const) {
        risk_distribution[lvl] += w.riskSummary.distribution_by_level[lvl] ?? 0
      }
      high_risk_changes += w.riskSummary.critical_high_count
    }
    recent_activity.push(...w.auditEvents)
  }

  recent_activity.sort((a, b) => b.timestamp.localeCompare(a.timestamp))

  return {
    total_tenders: all.length,
    amendments_analyzed,
    detected_changes,
    high_risk_changes,
    pending_reviews,
    risk_distribution,
    recent_activity: recent_activity.slice(0, 15),
    tenders: all
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
      .map(toSummaryItem),
  }
}

export function getDemoChecklistState(tenderId: string): ChecklistStateResponse {
  const w = getWorkspace(tenderId)
  if (!w) throw new Error(`Tender '${tenderId}' not found in browser storage.`)
  return {
    tender_id: w.tenderId,
    filename: w.tenderName,
    clauses: w.clauses,
    checklist: w.checklist,
    amendment_reports: w.corrigendumName
      ? [
          {
            report_id: `rep-${w.tenderId}`,
            tender_id: w.tenderId,
            filename: w.corrigendumName,
            created_at: w.createdAt,
            impacts: w.impacts,
          },
        ]
      : [],
  }
}

export function saveDemoChecklist(tenderId: string, items: ChecklistItem[]): ChecklistItem[] {
  const w = getWorkspace(tenderId)
  if (!w) throw new Error(`Tender '${tenderId}' not found in browser storage.`)
  saveWorkspace({ ...w, checklist: items })
  return items
}

export function reviewDemoChecklistItem(
  tenderId: string,
  itemId: string,
  payload: { status: ChecklistStatus; reviewer_name: string; reviewer_note?: string },
): ChecklistItem {
  const w = getWorkspace(tenderId)
  if (!w) throw new Error(`Tender '${tenderId}' not found in browser storage.`)
  const now = new Date().toISOString()
  let updatedItem: ChecklistItem | null = null

  const nextChecklist = w.checklist.map((item) => {
    if (item.item_id !== itemId) return item
    const prev = item.audit_trail.at(-1)
    const entry: AuditTrailEntry = {
      timestamp: now,
      amendment_id: 'HUMAN-REVIEW',
      change_type: 'CLARIFIED',
      previous_status: item.status,
      new_status: payload.status,
      delta_summary: `Human reviewer '${payload.reviewer_name}' updated status from ${item.status} to ${payload.status}.`,
      action_required: payload.reviewer_note || prev?.action_required || item.description,
      confidence_score: 1.0,
      needs_human_review: payload.status === 'NEEDS_CLARIFICATION' || payload.status === 'NEEDS_REREVIEW',
      review_reason: payload.reviewer_note || null,
      original_clause_ref: prev?.original_clause_ref ?? {
        clause_id: item.linked_clause_ids[0] ?? 'MANUAL',
        page_number: 0,
        excerpt: item.description.slice(0, 200),
      },
      amendment_ref: {
        amendment_id: 'HUMAN-REVIEW',
        page_number: prev?.amendment_ref.page_number ?? 0,
        excerpt: payload.reviewer_note || `Reviewed by ${payload.reviewer_name}`,
      },
      reviewer_name: payload.reviewer_name,
      reviewer_note: payload.reviewer_note || null,
      verification_source: 'HUMAN_VERIFIED',
    }
    updatedItem = {
      ...item,
      status: payload.status,
      reviewer_name: payload.reviewer_name,
      reviewer_note: payload.reviewer_note || null,
      last_reviewed_at: now,
      verification_source: 'HUMAN_VERIFIED',
      needs_human_review: payload.status === 'NEEDS_CLARIFICATION' || payload.status === 'NEEDS_REREVIEW',
      audit_trail: [...item.audit_trail, entry],
    }
    return updatedItem
  })

  if (!updatedItem) throw new Error(`Checklist item '${itemId}' not found.`)
  const target = updatedItem as ChecklistItem
  const prevStatus = w.checklist.find((i) => i.item_id === itemId)?.status ?? null

  const newEvent: AuditEventRecord = {
    event_id: makeEventId(),
    tender_id: tenderId,
    entity_type: 'checklist_item',
    entity_id: itemId,
    action: 'HUMAN_REVIEW_STATUS_UPDATE',
    previous_value: prevStatus,
    new_value: payload.status,
    actor: payload.reviewer_name,
    verification_source: 'HUMAN_VERIFIED',
    timestamp: now,
    note: payload.reviewer_note || null,
  }

  saveWorkspace({
    ...w,
    checklist: nextChecklist,
    auditEvents: [newEvent, ...w.auditEvents],
  })

  return target
}

export function getDemoExecutiveReport(tenderId: string): ExecutiveReportResponse {
  const w = getWorkspace(tenderId)
  if (!w) throw new Error(`Tender '${tenderId}' not found in browser storage.`)
  const breakdown: Record<string, number> = {
    PENDING: 0,
    IN_REVIEW: 0,
    VERIFIED: 0,
    REJECTED: 0,
    NEEDS_CLARIFICATION: 0,
    NEEDS_REREVIEW: 0,
  }
  for (const item of w.checklist) {
    breakdown[item.status] = (breakdown[item.status] ?? 0) + 1
  }
  const providers = [...new Set(w.impacts.map((i) => i.llm_provider_used).filter(Boolean))].sort()
  return {
    tender_id: w.tenderId,
    filename: w.tenderName,
    total_clauses: w.clauses.length,
    total_checklist_items: w.checklist.length,
    amendments_analyzed: w.impacts.length,
    items_needing_rereview: (breakdown.NEEDS_REREVIEW ?? 0) + (breakdown.NEEDS_CLARIFICATION ?? 0),
    human_review_flags: w.impacts.filter((i) => i.needs_human_review).length,
    checklist_status_breakdown: breakdown,
    llm_providers_used: providers,
    impacts: w.impacts,
    linked_audit_trail: w.checklist
      .filter((i) => i.audit_trail.length > 0)
      .map((i) => ({
        item_id: i.item_id,
        title: i.title,
        current_status: i.status,
        needs_human_review: i.needs_human_review,
        linked_clause_ids: i.linked_clause_ids,
        audit_entries: i.audit_trail,
      })),
    risk_summary: w.riskSummary ?? null,
    version_history: w.versionHistory ?? null,
    dependency_graph: w.dependencyGraph ?? null,
    audit_events: w.auditEvents,
    human_verified_count: w.checklist.filter(
      (i) => i.verification_source === 'HUMAN_VERIFIED' && i.status === 'VERIFIED',
    ).length,
    ai_generated_count: w.checklist.filter((i) => i.verification_source !== 'HUMAN_VERIFIED').length,
  }
}

export function getDemoTenderVersions(tenderId: string): TenderVersionHistoryResponse {
  const w = getWorkspace(tenderId)
  if (!w || !w.versionHistory) throw new Error('Version history not available.')
  return w.versionHistory
}

export function getDemoDependencyGraph(tenderId: string): DependencyGraphResponse {
  const w = getWorkspace(tenderId)
  if (!w || !w.dependencyGraph) throw new Error('Dependency graph not available.')
  return w.dependencyGraph
}

export function getDemoAuditEvents(tenderId: string): AuditEventRecord[] {
  return getWorkspace(tenderId)?.auditEvents ?? []
}
