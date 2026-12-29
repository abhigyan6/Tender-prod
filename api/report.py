import sys
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tender-amendment-engine"))

from core.models import (
    AmendmentImpact,
    AuditEventRecord,
    BidRiskSummary,
    ChecklistItem,
    DependencyGraphResponse,
    TenderVersionHistoryResponse,
)
from core.report_generator import generate_compliance_pdf_bytes

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class StatelessReportRequest(BaseModel):
    tender_id: str
    filename: str
    total_clauses: int = 0
    impacts: list[AmendmentImpact] = Field(default_factory=list)
    checklist: list[ChecklistItem] = Field(default_factory=list)
    risk_summary: Optional[BidRiskSummary] = None
    version_history: Optional[TenderVersionHistoryResponse] = None
    dependency_graph: Optional[DependencyGraphResponse] = None
    audit_events: list[AuditEventRecord] = Field(default_factory=list)


@app.post("/api/report")
def generate_report(payload: StatelessReportRequest):
    try:
        pdf_bytes = generate_compliance_pdf_bytes(
            tender_id=payload.tender_id,
            filename=payload.filename,
            total_clauses=payload.total_clauses,
            impacts=payload.impacts,
            checklist=payload.checklist,
            risk_summary=payload.risk_summary,
            version_history=payload.version_history,
            dependency_graph=payload.dependency_graph,
            audit_events=payload.audit_events,
        )
    except Exception as exc:
        raise HTTPException(500, f"PDF generation failed: {exc}") from exc

    safe_id = "".join(ch for ch in payload.tender_id if ch.isalnum() or ch in ("-", "_")) or "report"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="compliance_report_{safe_id}.pdf"',
            "Cache-Control": "no-store",
        },
    )
