"""
Unit tests for Phase 1: Advanced Intelligent Document Processing.

Covers:
- Clause/subclause/heading detection & source metadata preservation
- Multi-page clause continuation
- Repeated header/footer & page-number removal
- Table of contents skipping
- Multi-column reading-order reconstruction
- Table extraction & classification (financial, technical, eligibility, deadline, amendment_matrix)
- Scanned/image-only PDF detection & pluggable OCR fallback (never fabricating text)
- OCR low-confidence & failure handling
- Empty / corrupted / encrypted PDF error handling
- Corrigendum matrix table & trailing boilerplate handling
- Backward compatibility with legacy parser helpers & demo PDFs
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.clause_parser import (
    generate_initial_checklist,
    parse_amendment_document,
    parse_amendment_pdf,
    parse_tender_document,
    parse_tender_pdf,
)
from core.ocr import (
    CallableOcrBackend,
    OcrResult,
    UnavailableOcrBackend,
    detect_ocr_capabilities,
)
from core.table_extractor import classify_table, format_table_markdown


def _make_pdf_bytes(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page(width=595, height=842)
        rect = pymupdf.Rect(50, 50, 545, 790)
        page.insert_textbox(rect, text, fontsize=10.5, fontname="helv")
    data = doc.tobytes()
    doc.close()
    return data


def _make_image_only_pdf(width: int = 400, height: int = 300) -> bytes:
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(40, 40, 555, 500), stream=png_bytes)
    data = doc.tobytes()
    doc.close()
    return data


def _make_table_pdf(headers: list[str], rows: list[list[str]], title: str = "") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    top_y = 60.0
    if title:
        page.insert_text((45, top_y), title, fontsize=11, fontname="helv")
        top_y += 26.0

    all_rows = [headers] + rows
    ncols = len(headers)
    table_w = 505.0
    col_w = table_w / ncols
    row_h = 34.0
    left_x = 45.0

    for r_idx, row in enumerate(all_rows):
        y0 = top_y + r_idx * row_h
        y1 = y0 + row_h
        for c_idx, cell_text in enumerate(row):
            x0 = left_x + c_idx * col_w
            x1 = x0 + col_w
            rect = pymupdf.Rect(x0, y0, x1, y1)
            page.draw_rect(rect, color=(0, 0, 0), width=0.8)
            inner = pymupdf.Rect(x0 + 4, y0 + 5, x1 - 4, y1 - 3)
            page.insert_textbox(inner, cell_text, fontsize=8.5, fontname="helv")

    data = doc.tobytes()
    doc.close()
    return data


def _make_two_column_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_textbox(
        pymupdf.Rect(40, 35, 555, 65),
        "TENDER NOTICE NO: TEST/2026/099",
        fontsize=12,
        fontname="helv",
    )
    # Left column blocks (x: 40..275)
    page.insert_textbox(
        pymupdf.Rect(40, 90, 275, 160),
        "Clause 1.1: Scope\nSupply of battery modules at site A.",
        fontsize=10,
        fontname="helv",
    )
    page.insert_textbox(
        pymupdf.Rect(40, 180, 275, 260),
        "Clause 1.2: Delivery\nDelivery within 180 days from award.",
        fontsize=10,
        fontname="helv",
    )
    # Right column blocks (x: 315..555)
    page.insert_textbox(
        pymupdf.Rect(315, 90, 555, 160),
        "Clause 2.1: Warranty\nMinimum warranty period is five years.",
        fontsize=10,
        fontname="helv",
    )
    page.insert_textbox(
        pymupdf.Rect(315, 180, 555, 260),
        "Clause 2.2: Support\nOn-site engineering support required.",
        fontsize=10,
        fontname="helv",
    )
    data = doc.tobytes()
    doc.close()
    return data


def _make_repeated_header_footer_pdf() -> bytes:
    doc = pymupdf.open()
    pages_content = [
        "Clause 3.1: Financial Turnover\nMinimum average annual turnover of INR 100 Crore over three years.",
        "Clause 3.2: Net Worth\nBidder net worth must be at least INR 50 Crore as on closing date.",
        "Clause 3.3: Bid Security\nEarnest money deposit of INR 5 Crore valid for 90 days.",
    ]
    for idx, body in enumerate(pages_content, start=1):
        page = doc.new_page(width=595, height=842)
        # Repeated header inside top 12% margin band
        page.insert_text((45, 36), "GOVERNMENT OF GOA - PUBLIC WORKS DEPARTMENT", fontsize=9, fontname="helv")
        # Body
        page.insert_textbox(pymupdf.Rect(45, 120, 545, 650), body, fontsize=10.5, fontname="helv")
        # Repeated footer + page number inside bottom 12% margin band
        page.insert_text((45, 795), "Confidential Tender Document", fontsize=8.5, fontname="helv")
        page.insert_text((480, 795), f"Page {idx} of 3", fontsize=8.5, fontname="helv")
    data = doc.tobytes()
    doc.close()
    return data


def test_source_metadata_and_subclause_hierarchy():
    pdf = _make_pdf_bytes(
        [
            """Tender No: GSIDC/BESS/2026/014

Section III - Eligibility Criteria
All bidders must satisfy the following financial and technical conditions.

Clause 4.2: Security Deposit
General terms for bid and performance securities.

Clause 4.2(a): Earnest Money Deposit
Bidders shall submit INR 5 Crore as bank guarantee valid for 90 days.

4.2.1 Bank Rating Requirement
Guarantee must be issued by a Scheduled Commercial Bank.
"""
        ]
    )
    parsed = parse_tender_document(pdf, document_name="gsidc_tender.pdf", enable_ocr=False)

    assert parsed.quality.tender_id_detected == "GSIDC/BESS/2026/014"
    assert parsed.quality.status == "GOOD"
    assert parsed.quality.total_pages == 1
    assert parsed.quality.readable_pages == 1
    assert parsed.clauses

    by_id = {c.clause_id: c for c in parsed.clauses}
    assert "Clause 4.2(a)" in by_id
    emd = by_id["Clause 4.2(a)"]
    assert emd.document_name == "gsidc_tender.pdf"
    assert emd.page_number == 1
    assert emd.clause_number == "4.2(a)"
    assert emd.parent_clause_id == "Clause 4.2"
    assert emd.original_text == emd.text
    assert emd.extraction_method == "native"

    assert "Clause 4.2.1" in by_id
    assert by_id["Clause 4.2.1"].parent_clause_id == "Clause 4.2"


def test_multipage_clause_continuation():
    pdf = _make_pdf_bytes(
        [
            """Clause 5.1: Technical Specifications
The Battery Energy Storage System shall deliver at least 100 MW / 200 MWh.
First paragraph describes inverter protection requirements.""",
            """Second paragraph continues Clause 5.1 on page two with grid compliance rules.
Cells must meet IEC 62619:2022 standards and thermal safety testing.

Clause 5.2: Warranty Terms
Five year comprehensive maintenance warranty applies.""",
        ]
    )
    parsed = parse_tender_document(pdf, document_name="multi.pdf", enable_ocr=False)
    by_id = {c.clause_id: c for c in parsed.clauses}

    assert "Clause 5.1" in by_id
    c51 = by_id["Clause 5.1"]
    assert c51.page_number == 1
    assert c51.end_page_number == 2
    assert c51.page_numbers == [1, 2]
    assert c51.is_continuation is True
    assert "Second paragraph continues Clause 5.1" in c51.text
    assert parsed.quality.multi_page_clauses == 1


def test_repeated_headers_footers_removed():
    pdf = _make_repeated_header_footer_pdf()
    parsed = parse_tender_document(pdf, document_name="hf.pdf", enable_ocr=False)

    assert parsed.quality.headers_footers_removed >= 6
    full_text = "\n".join(c.text for c in parsed.clauses)
    assert "GOVERNMENT OF GOA" not in full_text
    assert "Confidential Tender Document" not in full_text
    assert "Page 2 of 3" not in full_text
    assert "Minimum average annual turnover" in full_text


def test_toc_page_skipped():
    pdf = _make_pdf_bytes(
        [
            """TABLE OF CONTENTS
Clause 1.1 Scope of Work ........................ 2
Clause 4.2 Earnest Money Deposit ................ 3
Clause 6.1 Bid Submission ....................... 4
""",
            """Clause 4.2: Earnest Money Deposit
Actual binding clause text requiring INR 5 Crore bank guarantee valid for 90 days.""",
        ]
    )
    parsed = parse_tender_document(pdf, document_name="toc.pdf", enable_ocr=False)
    assert 1 in parsed.quality.toc_pages_skipped
    assert len([c for c in parsed.clauses if c.clause_id == "Clause 4.2"]) == 1
    assert parsed.clauses[0].page_number == 2


def test_multicolumn_reading_order():
    pdf = _make_two_column_pdf()
    parsed = parse_tender_document(pdf, document_name="twocol.pdf", enable_ocr=False)

    assert 1 in parsed.quality.multi_column_pages
    order = [c.clause_id for c in parsed.clauses]
    # Left column clauses (1.1, 1.2) must appear before right column clauses (2.1, 2.2)
    assert order.index("Clause 1.1") < order.index("Clause 1.2") < order.index("Clause 2.1") < order.index("Clause 2.2")


def test_table_classification_and_extraction():
    assert classify_table(["Parameter", "Specification", "IEC Standard"], [["RTE", ">= 85%", "IEC 62619"]]) == "technical"
    assert classify_table(["Item", "Turnover Requirement", "Amount (INR Crore)"], [["Avg", "3 FY", "100"]]) == "financial"
    assert classify_table(["Event", "Last Date", "Bid Opening"], [["Submission", "20 May", "21 May"]]) == "deadline"
    assert classify_table(["Eligibility Criteria", "Minimum Experience", "Similar Work"], [["BESS", "50 MWh", "India"]]) == "eligibility"
    assert classify_table(["Clause Ref", "Existing Clause", "Revised Clause"], [["4.1", "90 days", "120 days"]]) == "amendment_matrix"

    pdf = _make_table_pdf(
        headers=["Parameter", "Minimum Requirement", "Standard"],
        rows=[
            ["Round Trip Efficiency", ">= 85% AC-AC", "IEC 62933"],
            ["Cell Compliance", "LFP Chemistry", "IEC 62619"],
        ],
        title="Clause 6.1: Technical Specifications",
    )
    parsed = parse_tender_document(pdf, document_name="tech_table.pdf", enable_ocr=False)
    assert parsed.quality.tables_extracted == 1
    tbl = parsed.tables[0]
    assert tbl.category == "technical"
    assert len(tbl.rows) == 2
    assert "Round Trip Efficiency" in tbl.markdown_text
    assert parsed.clauses[0].tables


def test_corrigendum_matrix_table_extraction():
    pdf = _make_table_pdf(
        headers=["Clause Ref", "Existing Clause", "Revised Clause"],
        rows=[
            ["Clause 4.1", "EMD valid for 90 days", "EMD valid for 120 days"],
            ["Clause 6.1", "Deadline 20 May 2026", "Deadline 15 June 2026"],
        ],
        title="CORRIGENDUM NO. 1",
    )
    parsed = parse_amendment_document(pdf, document_name="matrix_corr.pdf", enable_ocr=False)
    assert len(parsed.amendments) == 2
    assert parsed.amendments[0].referenced_clause_hint == "Clause 4.1"
    assert parsed.amendments[0].existing_text == "EMD valid for 90 days"
    assert parsed.amendments[0].revised_text == "EMD valid for 120 days"
    assert parsed.amendments[0].source_table is not None
    assert parsed.amendments[0].source_table.category == "amendment_matrix"


def test_scanned_pdf_without_ocr_never_fabricates_text():
    pdf = _make_image_only_pdf()
    parsed = parse_tender_document(
        pdf,
        document_name="scanned.pdf",
        enable_ocr=True,
        ocr_backend=UnavailableOcrBackend(),
    )
    assert parsed.clauses == []
    assert parsed.quality.unreadable_pages == [1]
    assert parsed.quality.ocr_status == "unavailable"
    assert parsed.quality.status == "POOR"
    assert any(w.code == "OCR_UNAVAILABLE" for w in parsed.warnings)


def test_scanned_pdf_with_ocr_backend():
    pdf = _make_image_only_pdf()
    fake_ocr = CallableOcrBackend(
        fn=lambda _img, _lang: OcrResult(
            text="Clause 4.2: Bid Validity\nBids shall remain valid for 120 days from submission deadline.",
            confidence=0.91,
            engine="paddleocr",
            success=True,
        ),
        name="paddleocr",
    )
    parsed = parse_tender_document(
        pdf,
        document_name="scanned_ok.pdf",
        enable_ocr=True,
        ocr_backend=fake_ocr,
    )
    assert parsed.quality.ocr_status == "completed"
    assert parsed.quality.ocr_pages == [1]
    assert parsed.quality.ocr_engine == "paddleocr"
    assert parsed.quality.readable_pages == 1
    assert len(parsed.clauses) == 1
    assert parsed.clauses[0].extraction_method == "ocr"
    assert parsed.clauses[0].ocr_confidence == 0.91


def test_ocr_low_confidence_and_failure_warnings():
    pdf = _make_image_only_pdf()
    low_conf_ocr = CallableOcrBackend(
        fn=lambda _img, _lang: OcrResult(
            text="Clause 1.1: Blur\nBlurry text recovered from poor scan quality.",
            confidence=0.45,
            engine="tesseract",
            success=True,
            warnings=["Low OCR confidence (0.45) from Tesseract; verify against scanned original."],
        ),
        name="tesseract",
    )
    parsed_low = parse_tender_document(pdf, enable_ocr=True, ocr_backend=low_conf_ocr)
    assert any(w.code == "OCR_LOW_CONFIDENCE" for w in parsed_low.warnings)
    assert parsed_low.quality.score < 100

    failing_ocr = CallableOcrBackend(
        fn=lambda _img, _lang: OcrResult(
            text="",
            confidence=None,
            engine="tesseract",
            success=False,
            error="Engine crashed on corrupt raster.",
        ),
        name="tesseract",
    )
    parsed_fail = parse_tender_document(pdf, enable_ocr=True, ocr_backend=failing_ocr)
    assert parsed_fail.clauses == []
    assert parsed_fail.quality.ocr_status == "failed"
    assert any(w.code == "OCR_FAILED" for w in parsed_fail.warnings)


def test_amendment_trailing_boilerplate_stripped():
    pdf = _make_pdf_bytes(
        [
            """CORRIGENDUM NO. 1
1. Clause 4.1: EMD validity is increased from 90 days to 120 days.
All other terms and conditions remain unchanged.
Authorized Signatory"""
        ]
    )
    parsed = parse_amendment_document(pdf, document_name="corr.pdf", enable_ocr=False)
    assert len(parsed.amendments) == 1
    assert "All other terms" not in parsed.amendments[0].raw_text
    assert "Authorized Signatory" not in parsed.amendments[0].raw_text


def test_invalid_and_empty_pdfs_raise_clean_errors():
    with pytest.raises(ValueError):
        parse_tender_document(b"", enable_ocr=False)

    with pytest.raises(Exception):
        parse_tender_document(b"not a real pdf file", enable_ocr=False)

    # Encrypted PDF
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((50, 50), "Secret tender content")
    enc_bytes = doc.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner123",
        user_pw="user123",
    )
    doc.close()
    with pytest.raises(ValueError, match="encrypted|password"):
        parse_tender_document(enc_bytes, enable_ocr=False)


def test_ocr_capabilities_dict_and_markdown_formatter():
    caps = detect_ocr_capabilities()
    assert set(caps.keys()) == {"paddleocr", "tesseract", "easyocr", "pymupdf_tessdata", "gemini_vision"}
    md = format_table_markdown(["Col A", "Col B"], [["1", "2|3"]])
    assert "| Col A | Col B |" in md
    assert "2\\|3" in md


def test_legacy_helpers_and_demo_pdfs_backward_compatible():
    # Verify legacy helpers on freshly built realistic demo PDFs
    import generate_demo_pdfs

    tender_bytes = _make_pdf_bytes(generate_demo_pdfs.TENDER_PAGES)
    corr_bytes = _make_pdf_bytes(generate_demo_pdfs.CORRIGENDUM_PAGES)

    clauses = parse_tender_pdf(tender_bytes)
    amendments = parse_amendment_pdf(corr_bytes)
    checklist = generate_initial_checklist(clauses)
    assert len(clauses) >= 4
    assert len(amendments) >= 3
    assert len(checklist) >= 4
    assert all(c.document_name for c in clauses)
    assert all(a.document_name for a in amendments)

    # Also ensure Git LFS pointer stubs raise a clear ValueError instead of crashing cryptically
    demo_tender = PROJECT_ROOT / "demo_data" / "sample_tender.pdf"
    if demo_tender.exists():
        raw = demo_tender.read_bytes()
        if raw.startswith(b"version https://git-lfs.github.com/spec/v1"):
            with pytest.raises(ValueError, match="Git LFS"):
                parse_tender_document(raw, enable_ocr=False)
        else:
            parsed_demo = parse_tender_document(raw, enable_ocr=False)
            assert parsed_demo.clauses
