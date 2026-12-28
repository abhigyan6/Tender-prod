import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import JSONResponse

# Reuse the engine in the nested Figma project.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tender-amendment-engine"))

from core.clause_graph import build_dependency_graph
from core.clause_parser import (
    generate_initial_checklist,
    parse_amendment_document,
    parse_tender_document,
)
from datetime import datetime, timezone
from core.impact_engine import analyze_amendments
from core.models import TenderVersionRecord
from core.risk_engine import build_bid_risk_summary
from core.store import apply_impacts_to_checklist, save_checklist, save_tender
from core.version_engine import (
    build_version_history_response,
    evaluate_clause_version_lineage,
    extract_amendment_metadata,
)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/api/compare")
def health():
    return {"status": "ok"}


@app.post("/api/compare")
def compare(tender: UploadFile, amendment: UploadFile):
    if (tender.size or 0) + (amendment.size or 0) > 4000000:
        raise HTTPException(413, "Choose PDFs smaller than 4 MB combined.")
    try:
        tender_doc = parse_tender_document(
            tender.file.read(),
            document_name=tender.filename or "tender.pdf",
            enable_ocr=False,
        )
        amendment_doc = parse_amendment_document(
            amendment.file.read(),
            document_name=amendment.filename or "corrigendum.pdf",
            enable_ocr=False,
        )
    except Exception as exc:
        raise HTTPException(422, "Use readable, unlocked PDF documents.") from exc
    clauses = tender_doc.clauses
    amendments = amendment_doc.amendments
    if not clauses or not amendments:
        raise HTTPException(422, "Both PDFs must contain selectable text.")
    if len(clauses) > 500 or len(amendments) > 100:
        raise HTTPException(422, "These documents exceed the demo limit. Try a shorter extract.")
    checklist = generate_initial_checklist(clauses)
    impacts = analyze_amendments(
        clauses=clauses,
        amendments=amendments,
        checklist=checklist,
        use_dense_model=False,
        tender_quality=tender_doc.quality,
        amendment_quality=amendment_doc.quality,
    )
    tender_id = uuid4().hex
    with TemporaryDirectory() as folder:
        database = Path(folder) / "review.db"
        save_tender(tender_id, tender.filename or "tender.pdf", clauses, db_path=database)
        save_checklist(tender_id, checklist, database)
        updated = apply_impacts_to_checklist(tender_id, impacts, database)

    risk_summary = build_bid_risk_summary(impacts)
    now_iso = datetime.now(timezone.utc).isoformat()
    v0 = TenderVersionRecord(
        version_id=f"{tender_id}:v0",
        tender_id=tender_id,
        version_number=0,
        version_label="Original Tender",
        doc_role="original",
        filename=tender.filename or "tender.pdf",
        upload_date=now_iso,
        processing_status="PROCESSED",
    )
    amd_meta = extract_amendment_metadata("\n".join(a.raw_text for a in amendments))
    v1 = TenderVersionRecord(
        version_id=f"{tender_id}:v1",
        tender_id=tender_id,
        version_number=1,
        version_label="Corrigendum 1",
        doc_role="amendment",
        filename=amendment.filename or "corrigendum.pdf",
        upload_date=now_iso,
        amendment_date=amd_meta["amendment_date"],  # type: ignore[arg-type]
        amendment_date_iso=amd_meta["amendment_date_iso"],  # type: ignore[arg-type]
        processing_status="PROCESSED",
        previous_version_id=v0.version_id,
        has_supersession_language=bool(amd_meta["has_supersession_language"]),
        supersedes_label=amd_meta["supersedes_label"],  # type: ignore[arg-type]
        changes_count=len(impacts),
    )
    entries = evaluate_clause_version_lineage(
        tender_id=tender_id,
        version_record=v1,
        impacts=impacts,
        original_clauses=clauses,
        prior_versions=[v0],
        prior_clause_entries=[],
    )
    version_history = build_version_history_response(
        tender_id=tender_id,
        filename=tender.filename or "tender.pdf",
        original_clauses=clauses,
        versions=[v0, v1],
        clause_entries=entries,
    )
    dependency_graph = build_dependency_graph(
        clauses=clauses,
        impacts=impacts,
        tender_id=tender_id,
    )

    response = JSONResponse({
        "tenderId": tender_id,
        "tenderName": tender.filename,
        "corrigendumName": amendment.filename,
        "clauses": [c.model_dump(mode="json") for c in clauses],
        "impacts": [i.model_dump(mode="json") for i in impacts],
        "checklist": [item.model_dump(mode="json") for item in updated],
        "tenderQuality": tender_doc.quality.model_dump(mode="json"),
        "corrigendumQuality": amendment_doc.quality.model_dump(mode="json"),
        "tenderTables": [t.model_dump(mode="json") for t in tender_doc.tables],
        "riskSummary": risk_summary.model_dump(mode="json"),
        "versionHistory": version_history.model_dump(mode="json"),
        "dependencyGraph": dependency_graph.model_dump(mode="json"),
    }, headers={"Cache-Control": "no-store"})
    if len(response.body) > 4000000:
        raise HTTPException(422, "Results exceed the demo limit. Try a shorter extract.")
    return response
