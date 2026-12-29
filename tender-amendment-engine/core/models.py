from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

ChecklistStatus = Literal[
    "PENDING",
    "IN_REVIEW",
    "VERIFIED",
    "REJECTED",
    "NEEDS_CLARIFICATION",
    "NEEDS_REREVIEW",  # legacy alias preserved for backward compatibility
]
VerificationSource = Literal["AI_GENERATED", "HUMAN_VERIFIED"]
AuditEntityType = Literal["checklist_item", "risk_assessment", "amendment_report"]
ChangeType = Literal["MODIFIED", "ADDED", "DELETED", "CLARIFIED"]
ChangeCategory = Literal[
    "ADDED",
    "DELETED",
    "MODIFIED",
    "REPLACED",
    "CLARIFIED",
    "NUMERICAL_CHANGE",
    "DEADLINE_CHANGE",
    "ELIGIBILITY_CHANGE",
    "FINANCIAL_CHANGE",
    "TECHNICAL_CHANGE",
    "UNCHANGED",
]
ChangeDirection = Literal[
    "INCREASED",
    "DECREASED",
    "EXTENDED",
    "SHORTENED",
    "STRICTER",
    "RELAXED",
    "SHIFTED",
    "ADDED",
    "REMOVED",
    "REPLACED",
    "CLARIFIED",
    "UNCHANGED",
    "UNKNOWN",
]
TableCategory = Literal[
    "financial",
    "technical",
    "eligibility",
    "deadline",
    "amendment_matrix",
    "general",
]
ExtractionMethod = Literal["native", "ocr", "hybrid", "table", "unreadable"]
WarningSeverity = Literal["info", "warning", "error"]
QualityStatus = Literal["GOOD", "FAIR", "POOR", "INCOMPLETE"]
OcrStatus = Literal["not_needed", "completed", "partial", "unavailable", "failed"]
RiskCategory = Literal[
    "ELIGIBILITY_RISK",
    "FINANCIAL_RISK",
    "TECHNICAL_RISK",
    "DEADLINE_RISK",
    "DOCUMENTATION_RISK",
    "CONTRACTUAL_RISK",
    "OPERATIONAL_RISK",
]
RiskLevel = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
LineageStatus = Literal[
    "EFFECTIVE",
    "SUPERSEDED",
    "REPEATED",
    "REVERTED",
    "CONFLICT",
    "UNRESOLVED",
    "UNCHANGED",
]
VersionProcessingStatus = Literal["PROCESSED", "DUPLICATE", "INCOMPLETE", "FAILED"]
ClauseRelationType = Literal[
    "DEPENDS_ON",
    "REFERENCES",
    "SUPPORTS",
    "CONTRADICTS",
    "QUALIFIES",
    "REQUIRES_DOCUMENTATION_FOR",
]
ImpactPropagationType = Literal["DIRECT", "INDIRECT", "NONE"]


class ExtractionWarning(BaseModel):
    code: str
    severity: WarningSeverity = "warning"
    message: str
    page_number: Optional[int] = None


class ExtractedTable(BaseModel):
    table_id: str
    document_name: str = ""
    page_number: int = 1
    table_index: int = 0
    category: TableCategory = "general"
    section_heading: str = ""
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    markdown_text: str = ""
    bbox: Optional[list[float]] = None


class PageExtractionInfo(BaseModel):
    page_number: int
    text_length: int = 0
    image_count: int = 0
    column_count: int = 1
    method: ExtractionMethod = "native"
    ocr_used: bool = False
    ocr_engine: Optional[str] = None
    ocr_confidence: Optional[float] = None
    table_count: int = 0
    headers_footers_removed: int = 0
    is_toc: bool = False
    readable: bool = True
    warnings: list[str] = Field(default_factory=list)


class DocumentExtractionQuality(BaseModel):
    score: int = Field(default=100, ge=0, le=100)
    status: QualityStatus = "GOOD"
    total_pages: int = 0
    readable_pages: int = 0
    unreadable_pages: list[int] = Field(default_factory=list)
    ocr_pages: list[int] = Field(default_factory=list)
    ocr_status: OcrStatus = "not_needed"
    ocr_engine: Optional[str] = None
    multi_column_pages: list[int] = Field(default_factory=list)
    tables_extracted: int = 0
    table_categories: dict[str, int] = Field(default_factory=dict)
    headers_footers_removed: int = 0
    toc_pages_skipped: list[int] = Field(default_factory=list)
    clauses_extracted: int = 0
    multi_page_clauses: int = 0
    tender_id_detected: Optional[str] = None
    warnings: list[ExtractionWarning] = Field(default_factory=list)
    pages: list[PageExtractionInfo] = Field(default_factory=list)


class TenderClause(BaseModel):
    clause_id: str
    title: str = ""
    text: str
    page_number: int = 1
    document_name: str = ""
    clause_number: str = ""
    section_heading: str = ""
    parent_clause_id: Optional[str] = None
    original_text: str = ""
    page_numbers: list[int] = Field(default_factory=list)
    end_page_number: Optional[int] = None
    extraction_method: ExtractionMethod = "native"
    ocr_confidence: Optional[float] = None
    tables: list[ExtractedTable] = Field(default_factory=list)
    is_continuation: bool = False


class AmendmentItem(BaseModel):
    form_field: Optional[str] = None
    amendment_id: str
    raw_text: str
    referenced_clause_hint: Optional[str] = None
    page_number: int = 1
    document_name: str = ""
    page_numbers: list[int] = Field(default_factory=list)
    extraction_method: ExtractionMethod = "native"
    ocr_confidence: Optional[float] = None
    source_table: Optional[ExtractedTable] = None
    existing_text: Optional[str] = None
    revised_text: Optional[str] = None


class ClauseRef(BaseModel):
    clause_id: str
    page_number: int
    excerpt: str


class AmendmentRef(BaseModel):
    amendment_id: str
    page_number: int
    excerpt: str


class AffectedChecklistAction(BaseModel):
    item_id: str
    action_required: str


class DiffSegment(BaseModel):
    op: Literal["equal", "delete", "insert"]
    text: str


class EvidenceGrounding(BaseModel):
    original_quote_verified: bool = False
    amendment_quote_verified: bool = False
    original_document_name: str = ""
    original_clause_number: str = ""
    original_page_number: int = 0
    amendment_document_name: str = ""
    amendment_clause_number: str = ""
    amendment_page_number: int = 0
    original_excerpt: str = ""
    amendment_excerpt: str = ""
    verification_notes: list[str] = Field(default_factory=list)


class RiskFactorBreakdown(BaseModel):
    requirement_type_score: float = Field(default=0.0, ge=0.0, le=100.0)
    change_severity_score: float = Field(default=0.0, ge=0.0, le=100.0)
    mandatory_impact_score: float = Field(default=0.0, ge=0.0, le=100.0)
    financial_impact_score: float = Field(default=0.0, ge=0.0, le=100.0)
    eligibility_impact_score: float = Field(default=0.0, ge=0.0, le=100.0)
    deadline_proximity_score: float = Field(default=0.0, ge=0.0, le=100.0)
    uncertainty_penalty: float = Field(default=0.0, ge=0.0, le=40.0)
    notes: list[str] = Field(default_factory=list)


class ChangeRiskAssessment(BaseModel):
    change_id: str
    amendment_id: str
    clause_id: str
    risk_category: RiskCategory
    risk_level: RiskLevel
    risk_score: int = Field(ge=0, le=100)
    reason: str
    potential_impact: str
    recommended_action: str
    needs_human_review: bool = False
    review_reason: Optional[str] = None
    factor_breakdown: RiskFactorBreakdown = Field(default_factory=RiskFactorBreakdown)
    scoring_explanation: str = ""
    disclaimer: str = (
        "Advisory risk assessment only. Does not constitute a legal opinion or final "
        "eligibility determination. Missing evidence is never treated as proof of compliance."
    )


class BidRiskSummary(BaseModel):
    overall_score: int = Field(default=0, ge=0, le=100)
    overall_level: RiskLevel = "LOW"
    total_changes: int = 0
    distribution_by_level: dict[str, int] = Field(default_factory=dict)
    distribution_by_category: dict[str, int] = Field(default_factory=dict)
    critical_high_count: int = 0
    pending_human_reviews: int = 0
    financial_impact_summary: str = ""
    eligibility_impact_summary: str = ""
    technical_impact_summary: str = ""
    recommended_actions: list[dict[str, str]] = Field(default_factory=list)
    scoring_explanation: str = ""
    score_formula_breakdown: dict[str, float] = Field(default_factory=dict)
    disclaimer: str = (
        "Advisory risk intelligence only. Does not make final legal or eligibility decisions; "
        "missing or unverified evidence is flagged for human review, never assumed compliant."
    )
    assessments: list[ChangeRiskAssessment] = Field(default_factory=list)


class TenderVersionRecord(BaseModel):
    version_id: str
    tender_id: str
    report_id: Optional[str] = None
    version_number: int = 0
    version_label: str
    doc_role: Literal["original", "amendment"] = "amendment"
    filename: str
    sha256: str = ""
    upload_date: str
    amendment_date: Optional[str] = None
    amendment_date_iso: Optional[str] = None
    processing_status: VersionProcessingStatus = "PROCESSED"
    previous_version_id: Optional[str] = None
    has_supersession_language: bool = False
    supersedes_label: Optional[str] = None
    changes_count: int = 0
    warnings: list[str] = Field(default_factory=list)


class ClauseVersionEntry(BaseModel):
    clause_version_id: str
    tender_id: str
    version_id: str
    version_number: int
    version_label: str
    clause_id: str
    previous_clause_version_id: Optional[str] = None
    change_id: Optional[str] = None
    lineage_status: LineageStatus = "EFFECTIVE"
    previous_value: Optional[str] = None
    new_value: Optional[str] = None
    effective_text: str = ""
    amendment_date: Optional[str] = None
    upload_date: str = ""
    is_current_effective: bool = False
    conflict_reason: Optional[str] = None
    needs_human_review: bool = False
    delta_summary: str = ""
    has_supersession_language: bool = False


class ConsolidatedRequirement(BaseModel):
    clause_id: str
    title: str = ""
    section_heading: str = ""
    original_page: int = 1
    original_text: str
    effective_text: str
    effective_value: Optional[str] = None
    previous_value: Optional[str] = None
    effective_version_label: str = "Original Tender"
    effective_version_number: int = 0
    status: LineageStatus = "UNCHANGED"
    change_count: int = 0
    needs_human_review: bool = False
    conflict_reason: Optional[str] = None
    history: list[ClauseVersionEntry] = Field(default_factory=list)


class TenderVersionHistoryResponse(BaseModel):
    tender_id: str
    filename: str
    total_versions: int = 0
    total_corrigenda: int = 0
    conflicts_count: int = 0
    unresolved_count: int = 0
    reverted_count: int = 0
    repeated_count: int = 0
    superseded_count: int = 0
    versions: list[TenderVersionRecord] = Field(default_factory=list)
    consolidated_requirements: list[ConsolidatedRequirement] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ClauseEntities(BaseModel):
    clause_id: str
    entities: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    referenced_clauses: list[str] = Field(default_factory=list)
    amounts: list[str] = Field(default_factory=list)
    durations: list[str] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)


class ClauseRelationshipEdge(BaseModel):
    edge_id: str
    source_clause_id: str
    target_clause_id: str
    relationship_type: ClauseRelationType
    reason: str
    evidence_excerpt: str
    source_page: int = 1
    target_page: int = 1
    shared_entities: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human_review: bool = False
    detection_method: str = "contextual_rule"


class ClauseGraphNode(BaseModel):
    clause_id: str
    title: str = ""
    section_heading: str = ""
    page_number: int = 1
    impact_type: ImpactPropagationType = "NONE"
    change_category: Optional[str] = None
    risk_level: Optional[str] = None
    hop_distance: int = 0
    amended_by: Optional[str] = None
    via_clause_id: Optional[str] = None
    impact_reason: Optional[str] = None
    entities: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    degree: int = 0


class IndirectClauseImpact(BaseModel):
    affected_clause_id: str
    source_amended_clause_id: str
    amendment_id: str
    relationship_type: ClauseRelationType
    via_clause_id: str
    hop_distance: int = 1
    reason: str
    evidence_excerpt: str = ""
    source_page: int = 1
    target_page: int = 1
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human_review: bool = False


class DependencyGraphResponse(BaseModel):
    tender_id: str = ""
    graph_engine: str = "networkx"
    total_nodes: int = 0
    total_edges: int = 0
    direct_impacts_count: int = 0
    indirect_impacts_count: int = 0
    contradictions_count: int = 0
    uncertain_edges_count: int = 0
    nodes: list[ClauseGraphNode] = Field(default_factory=list)
    edges: list[ClauseRelationshipEdge] = Field(default_factory=list)
    indirect_impacts: list[IndirectClauseImpact] = Field(default_factory=list)
    relationship_counts: dict[str, int] = Field(default_factory=dict)


class AmendmentImpact(BaseModel):
    change_type: ChangeType
    original_clause_ref: ClauseRef
    amendment_ref: AmendmentRef
    delta_summary: str
    affected_checklist_items: list[AffectedChecklistAction] = Field(default_factory=list)
    confidence_score: float = Field(ge=0.0, le=1.0)
    needs_human_review: bool
    review_reason: Optional[str] = None
    llm_provider_used: str = "heuristic"
    match_method: Optional[str] = None
    match_details: Optional[dict[str, Any]] = None
    # Phase 2: structured semantic change detection fields (backward-compatible defaults)
    change_id: str = ""
    amendment_clause_id: str = ""
    change_category: ChangeCategory = "MODIFIED"
    old_requirement: str = ""
    new_requirement: str = ""
    changed_parameter: Optional[str] = None
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    old_numerical_value: Optional[float] = None
    new_numerical_value: Optional[float] = None
    old_date: Optional[str] = None
    new_date: Optional[str] = None
    date_kind: Optional[str] = None
    unit: Optional[str] = None
    change_direction: ChangeDirection = "UNKNOWN"
    impact_explanation: str = ""
    is_unchanged: bool = False
    moved_or_renamed: bool = False
    financial_years_old: list[str] = Field(default_factory=list)
    financial_years_new: list[str] = Field(default_factory=list)
    evidence_verified: bool = False
    evidence_details: Optional[EvidenceGrounding] = None
    confidence_breakdown: Optional[dict[str, float]] = None
    original_diff_segments: list[DiffSegment] = Field(default_factory=list)
    amendment_diff_segments: list[DiffSegment] = Field(default_factory=list)
    risk_assessment: Optional[ChangeRiskAssessment] = None
    verification_source: VerificationSource = "AI_GENERATED"


class AuditTrailEntry(BaseModel):
    timestamp: str
    amendment_id: str
    change_type: ChangeType
    previous_status: ChecklistStatus
    new_status: ChecklistStatus
    delta_summary: str
    action_required: str
    confidence_score: float
    needs_human_review: bool
    review_reason: Optional[str] = None
    original_clause_ref: ClauseRef
    amendment_ref: AmendmentRef
    reviewer_name: Optional[str] = None
    reviewer_note: Optional[str] = None
    verification_source: VerificationSource = "AI_GENERATED"


class AuditEventRecord(BaseModel):
    event_id: str
    tender_id: str
    entity_type: AuditEntityType
    entity_id: str
    action: str
    previous_value: Optional[str] = None
    new_value: Optional[str] = None
    actor: str = "AI_PIPELINE"
    verification_source: VerificationSource = "AI_GENERATED"
    note: Optional[str] = None
    timestamp: str


class ChecklistItemReviewRequest(BaseModel):
    status: ChecklistStatus
    reviewer_name: str = Field(min_length=1, max_length=120)
    reviewer_note: Optional[str] = Field(default=None, max_length=2000)


class RiskAssessmentReviewRequest(BaseModel):
    risk_level: Optional[RiskLevel] = None
    risk_score: Optional[int] = Field(default=None, ge=0, le=100)
    needs_human_review: Optional[bool] = None
    reviewer_name: str = Field(min_length=1, max_length=120)
    reviewer_note: Optional[str] = Field(default=None, max_length=2000)


class ChecklistItem(BaseModel):
    item_id: str
    title: str
    description: str
    linked_clause_ids: list[str] = Field(default_factory=list)
    status: ChecklistStatus = "PENDING"
    needs_human_review: bool = False
    reviewer_name: Optional[str] = None
    reviewer_note: Optional[str] = None
    last_reviewed_at: Optional[str] = None
    verification_source: VerificationSource = "AI_GENERATED"
    audit_trail: list[AuditTrailEntry] = Field(default_factory=list)


class ChecklistUpsertRequest(BaseModel):
    items: list[ChecklistItem]


class TenderIngestResponse(BaseModel):
    tender_id: str
    filename: str
    clauses_extracted: int
    clauses: list[TenderClause]
    checklist: list[ChecklistItem]
    extraction_quality: Optional[DocumentExtractionQuality] = None
    tables: list[ExtractedTable] = Field(default_factory=list)
    warnings: list[ExtractionWarning] = Field(default_factory=list)


class AmendmentAnalysisResponse(BaseModel):
    report_id: str
    tender_id: str
    filename: str
    amendments_parsed: int
    impacts: list[AmendmentImpact]
    updated_checklist: list[ChecklistItem]
    extraction_quality: Optional[DocumentExtractionQuality] = None
    tables: list[ExtractedTable] = Field(default_factory=list)
    warnings: list[ExtractionWarning] = Field(default_factory=list)
    risk_summary: Optional[BidRiskSummary] = None
    version_record: Optional[TenderVersionRecord] = None
    version_history: Optional[TenderVersionHistoryResponse] = None
    dependency_graph: Optional[DependencyGraphResponse] = None


class ChecklistStateResponse(BaseModel):
    tender_id: str
    filename: str
    clauses: list[TenderClause]
    checklist: list[ChecklistItem]
    amendment_reports: list[dict[str, Any]]


class ExecutiveReportResponse(BaseModel):
    tender_id: str
    filename: str
    total_clauses: int
    total_checklist_items: int
    amendments_analyzed: int
    items_needing_rereview: int
    human_review_flags: int
    checklist_status_breakdown: dict[str, int]
    llm_providers_used: list[str]
    impacts: list[AmendmentImpact]
    linked_audit_trail: list[dict[str, Any]]
    risk_summary: Optional[BidRiskSummary] = None
    audit_events: list[AuditEventRecord] = Field(default_factory=list)
    version_history: Optional[TenderVersionHistoryResponse] = None
    ai_generated_count: int = 0
    human_verified_count: int = 0
