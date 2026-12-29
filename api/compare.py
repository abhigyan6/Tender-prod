import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional
from uuid import uuid4

from fastapi import FastAPI, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

# Reuse the engine in the nested project.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tender-amendment-engine"))

from core.clause_graph import build_dependency_graph
from core.clause_parser import (
    generate_initial_checklist,
    parse_amendment_document,
    parse_tender_document,
)
from core.impact_engine import analyze_amendments
from core.models import (
    AmendmentImpact,
    ChecklistItem,
    ClauseVersionEntry,
    TenderClause,
    TenderVersionRecord,
)
from core.ocr import detect_ocr_capabilities
from core.risk_engine import build_bid_risk_summary
from core.store import apply_impacts_to_checklist, save_checklist, save_tender
from core.version_engine import (
    build_version_history_response,
    evaluate_clause_version_lineage,
    extract_amendment_metadata,
)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def _runtime_capabilities() -> dict:
    gemini_key = bool(os.environ.get("GEMINI_API_KEY", "").strip())
    groq_key = bool(os.environ.get("GROQ_API_KEY", "").strip())
    openai_key = bool(os.environ.get("OPENAI_API_KEY", "").strip())
    supa_url = bool(os.environ.get("SUPABASE_URL", "").strip())
    supa_key = bool(
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        or os.environ.get("SUPABASE_ANON_KEY", "").strip()
    )
    llm_provider = (
        "gemini"
        if gemini_key
        else "groq"
        if groq_key
        else "openai"
        if openai_key
        else "heuristic"
    )
    return {
        "ocr": detect_ocr_capabilities(),
        "dense_embeddings": {
            "available": gemini_key,
            "engine": (
                f"gemini:{os.environ.get('GEMINI_EMBEDDING_MODEL', 'gemini-embedding-001').strip()}"
                if gemini_key
                else "hashed_ngram"
            ),
        },
        "llm": {
            "available": gemini_key or groq_key or openai_key,
            "provider": llm_provider,
        },
        "shared_db": {
            "configured": supa_url and supa_key,
            "provider": "supabase" if (supa_url and supa_key) else "browser_local",
        },
    }


@app.get("/api/compare")
def health(probe: bool = False):
    data = {"status": "ok", **_runtime_capabilities()}
    if probe:
        import requests as _req
        from core.impact_engine import _resolve_gemini_model

        gk = os.environ.get("GEMINI_API_KEY", "").strip()
        probe_out: dict = {}
        if gk:
            import time as _t
            from core.impact_engine import _resolve_gemini_model

            model = _resolve_gemini_model(gk)
            probe_out["resolved_model"] = model
            probe_out["tests"] = {}
            for cand in dict.fromkeys([model, "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash", "gemini-2.0-flash"]):
                t0 = _t.monotonic()
                try:
                    r = _req.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{cand}:generateContent?key={gk}",
                        json={
                            "contents": [{"parts": [{"text": "Reply OK"}]}],
                            "generationConfig": {"maxOutputTokens": 16},
                        },
                        timeout=8,
                    )
                    probe_out["tests"][cand] = {
                        "status": r.status_code,
                        "ms": round((_t.monotonic() - t0) * 1000),
                    }
                    if r.status_code != 200:
                        probe_out["tests"][cand]["err"] = r.json().get("error", {}).get("message", "")[:120]
                except Exception as exc:
                    probe_out["tests"][cand] = {"err": str(exc)[:100], "ms": round((_t.monotonic() - t0) * 1000)}
            emb_model = os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").strip()
            try:
                er = _req.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{emb_model}:batchEmbedContents?key={gk}",
                    json={"requests": [{"model": f"models/{emb_model}", "content": {"parts": [{"text": "test"}]}}]},
                    timeout=10,
                )
                probe_out["embed_status"] = er.status_code
                if er.status_code != 200:
                    probe_out["embed_error"] = er.json().get("error", {}).get("message", "")[:200]
            except Exception as exc:
                probe_out["embed_error"] = str(exc)[:200]
        data["probe"] = probe_out
    return data


@app.post("/api/compare")
def compare(
    amendment: UploadFile,
    tender: Optional[UploadFile] = None,
    tender_id: Optional[str] = Form(default=None),
    tender_name: Optional[str] = Form(default=None),
    original_clauses_json: Optional[str] = Form(default=None),
    prior_checklist_json: Optional[str] = Form(default=None),
    prior_impacts_json: Optional[str] = Form(default=None),
    prior_versions_json: Optional[str] = Form(default=None),
    prior_entries_json: Optional[str] = Form(default=None),
):
    is_chained = bool(original_clauses_json)
    if not is_chained and tender is None:
        raise HTTPException(422, "Upload both an original tender PDF and a corrigendum PDF.")

    tender_size = (tender.size or 0) if tender is not None else 0
    if tender_size + (amendment.size or 0) > 4000000:
        raise HTTPException(413, "Choose PDFs smaller than 4 MB combined.")

    now_iso = datetime.now(timezone.utc).isoformat()
    resolved_tender_id = (tender_id or "").strip() or uuid4().hex
    resolved_tender_name = (
        (tender.filename if tender is not None else None)
        or (tender_name or "").strip()
        or "tender.pdf"
    )
    resolved_amd_name = amendment.filename or "corrigendum.pdf"

    caps = _runtime_capabilities()
    ocr_enabled = any(caps["ocr"].values())
    dense_enabled = bool(caps["dense_embeddings"]["available"])

    try:
        amendment_doc = parse_amendment_document(
            amendment.file.read(),
            document_name=resolved_amd_name,
            enable_ocr=ocr_enabled,
        )
    except Exception as exc:
        raise HTTPException(422, "Use readable, unlocked PDF documents.") from exc

    if is_chained:
        try:
            clauses = [TenderClause(**c) for c in json.loads(original_clauses_json or "[]")]
            checklist = (
                [ChecklistItem(**item) for item in json.loads(prior_checklist_json)]
                if prior_checklist_json
                else generate_initial_checklist(clauses)
            )
            prior_impacts = (
                [AmendmentImpact(**imp) for imp in json.loads(prior_impacts_json)]
                if prior_impacts_json
                else []
            )
            prior_versions = (
                [TenderVersionRecord(**v) for v in json.loads(prior_versions_json)]
                if prior_versions_json
                else []
            )
            prior_entries = (
                [ClauseVersionEntry(**e) for e in json.loads(prior_entries_json)]
                if prior_entries_json
                else []
            )
        except Exception as exc:
            raise HTTPException(422, "Invalid prior tender snapshot.") from exc
        tender_quality_payload = None
        tender_tables_payload = None
    else:
        assert tender is not None
        try:
            tender_doc = parse_tender_document(
                tender.file.read(),
                document_name=resolved_tender_name,
                enable_ocr=ocr_enabled,
            )
        except Exception as exc:
            raise HTTPException(422, "Use readable, unlocked PDF documents.") from exc
        clauses = tender_doc.clauses
        checklist = generate_initial_checklist(clauses)
        prior_impacts = []
        prior_versions = []
        prior_entries = []
        tender_quality_payload = tender_doc.quality.model_dump(mode="json")
        tender_tables_payload = [t.model_dump(mode="json") for t in tender_doc.tables]

    amendments = amendment_doc.amendments
    if not clauses or not amendments:
        raise HTTPException(422, "Both PDFs must contain selectable text.")
    if len(clauses) > 500 or len(amendments) > 100:
        raise HTTPException(422, "These documents exceed the demo limit. Try a shorter extract.")

    new_impacts = analyze_amendments(
        clauses=clauses,
        amendments=amendments,
        checklist=checklist,
        use_dense_model=dense_enabled,
        tender_quality=None if is_chained else tender_doc.quality,  # type: ignore[possibly-undefined]
        amendment_quality=amendment_doc.quality,
    )

    with TemporaryDirectory() as folder:
        database = Path(folder) / "review.db"
        save_tender(resolved_tender_id, resolved_tender_name, clauses, db_path=database)
        save_checklist(resolved_tender_id, checklist, database)
        updated = apply_impacts_to_checklist(resolved_tender_id, new_impacts, database)

    all_impacts = [*prior_impacts, *new_impacts]
    risk_summary = build_bid_risk_summary(all_impacts)

    if not prior_versions:
        v0 = TenderVersionRecord(
            version_id=f"{resolved_tender_id}:v0",
            tender_id=resolved_tender_id,
            version_number=0,
            version_label="Original Tender",
            doc_role="original",
            filename=resolved_tender_name,
            upload_date=now_iso,
            processing_status="PROCESSED",
        )
        prior_versions = [v0]

    next_ver_num = max(v.version_number for v in prior_versions) + 1
    amd_meta = extract_amendment_metadata("\n".join(a.raw_text for a in amendments))
    new_version = TenderVersionRecord(
        version_id=f"{resolved_tender_id}:v{next_ver_num}",
        tender_id=resolved_tender_id,
        version_number=next_ver_num,
        version_label=f"Corrigendum {next_ver_num}",
        doc_role="amendment",
        filename=resolved_amd_name,
        upload_date=now_iso,
        amendment_date=amd_meta["amendment_date"],  # type: ignore[arg-type]
        amendment_date_iso=amd_meta["amendment_date_iso"],  # type: ignore[arg-type]
        processing_status="PROCESSED",
        previous_version_id=prior_versions[-1].version_id,
        has_supersession_language=bool(amd_meta["has_supersession_language"]),
        supersedes_label=amd_meta["supersedes_label"],  # type: ignore[arg-type]
        changes_count=len(new_impacts),
    )

    new_entries = evaluate_clause_version_lineage(
        tender_id=resolved_tender_id,
        version_record=new_version,
        impacts=new_impacts,
        original_clauses=clauses,
        prior_versions=prior_versions,
        prior_clause_entries=prior_entries,
    )
    all_versions = [*prior_versions, new_version]
    all_entries = [*prior_entries, *new_entries]

    version_history = build_version_history_response(
        tender_id=resolved_tender_id,
        filename=resolved_tender_name,
        original_clauses=clauses,
        versions=all_versions,
        clause_entries=all_entries,
    )
    dependency_graph = build_dependency_graph(
        clauses=clauses,
        impacts=all_impacts,
        tender_id=resolved_tender_id,
    )

    payload = {
        "tenderId": resolved_tender_id,
        "tenderName": resolved_tender_name,
        "corrigendumName": resolved_amd_name,
        "clauses": [c.model_dump(mode="json") for c in clauses],
        "impacts": [i.model_dump(mode="json") for i in all_impacts],
        "checklist": [item.model_dump(mode="json") for item in updated],
        "tenderQuality": tender_quality_payload,
        "corrigendumQuality": amendment_doc.quality.model_dump(mode="json"),
        "tenderTables": tender_tables_payload,
        "riskSummary": risk_summary.model_dump(mode="json"),
        "versionHistory": version_history.model_dump(mode="json"),
        "dependencyGraph": dependency_graph.model_dump(mode="json"),
    }
    response = JSONResponse(payload, headers={"Cache-Control": "no-store"})
    if len(response.body) > 4000000:
        raise HTTPException(422, "Results exceed the demo limit. Try a shorter extract.")
    return response
