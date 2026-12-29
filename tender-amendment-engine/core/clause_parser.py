from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

import pymupdf

from core.models import (
    AmendmentItem,
    ChecklistItem,
    DocumentExtractionQuality,
    ExtractedTable,
    ExtractionMethod,
    ExtractionWarning,
    OcrStatus,
    PageExtractionInfo,
    QualityStatus,
    TenderClause,
)
from core.ocr import OcrBackend, get_ocr_backend, ocr_pdf_page
from core.table_extractor import (
    block_overlaps_table,
    detect_amendment_matrix_columns,
    extract_tables_from_page,
)

logger = logging.getLogger(__name__)

MIN_READABLE_TEXT_CHARS = 40

# Matches explicit clause/section/para headings at the start of a line
EXPLICIT_CLAUSE_RE = re.compile(
    r"^\s*(?P<label>(?:Sub-?[Cc]lause|Clause|Section|Para(?:graph)?|Article|Schedule|Annexure)"
    r"\s+[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*(?:\([a-zA-Z0-9]+\))*)"
    r"(?:\s*[:\-–—]\s*(?P<title>[^\n]{1,140}))?"
    r"(?:\s+(?P<rest>.*))?$"
)

# Matches numbered headings like "4.2(b) Performance Bank Guarantee" or "2.1.3 Technical"
NUMERIC_CLAUSE_RE = re.compile(
    r"^\s*(?P<num>\d+(?:\.\d+)+(?:\([a-zA-Z0-9]+\))*)"
    r"(?:\s*[:\-–—]?\s+(?P<title>[A-Z][^\n]{1,120}))?$"
)

# Matches single-level top headings like "1. Scope of Work" or "2: Eligibility Criteria"
TOP_LEVEL_CLAUSE_RE = re.compile(
    r"^\s*(?P<num>\d{1,2})\s*[.)\-–—:]\s+(?P<title>[A-Z][A-Za-z0-9 &/,()\-]{2,80})$"
)

# Matches ALL-CAPS section headers like "TECHNICAL SPECIFICATIONS:" or "FINANCIAL"
CAPS_HEADER_RE = re.compile(
    r"^\s*(?P<header>[A-Z][A-Z0-9 &/\-]{3,55}):?\s*$"
)

# Matches standalone page markers such as "Page 2 of 10", "- 3 -", "4 / 12"
PAGE_MARKER_RE = re.compile(
    r"^\s*(?:page\s+\d+(?:\s*(?:of|/)\s*\d+)?|[-–—]?\s*\d+\s*[-–—]?|\d+\s*/\s*\d+)\s*$",
    re.IGNORECASE,
)

# Matches Table of Contents dot-leader lines
TOC_LINE_RE = re.compile(r"\.{4,}\s*\d+\s*$")

# Matches common tender/NIT/RfS reference IDs
TENDER_ID_RE = re.compile(
    r"\b(?:tender|nit|rfp|rfs)\s*(?:no\.?|number|ref\.?)?\s*[:\-]?\s*"
    r"((?=[^\s]*\d)[A-Z0-9][A-Z0-9/\-\(\)\.]{4,})",
    re.IGNORECASE,
)

# Matches discrete amendment / corrigendum items
AMENDMENT_START_RE = re.compile(
    r"^\s*(?:"
    r"(?:Amendment|Corrigendum|Addendum|Clarification|Sl\.?\s*No\.?|Sr\.?\s*No\.?|Item)\s*#?\s*\d+(?:\.\d+)?"
    r"|\(\d+\)"
    r"|\d+[.)]"
    r")\s*[:\-–—.]?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)

# Trailing boilerplate lines in corrigenda that should not pollute the final item
TRAILING_BOILERPLATE_RE = re.compile(
    r"^(?:all\s+other\s+terms(?:\s+and\s+conditions)?\s+remain\s+unchanged|"
    r"issued\s+with\s+the\s+approval|"
    r"authorized\s+signatory|"
    r"superintending\s+engineer|"
    r"executive\s+engineer|"
    r"chief\s+engineer|"
    r"copy\s+to\s*:)",
    re.IGNORECASE,
)

# Extracts an explicit clause/section/para reference anywhere inside an amendment text
CLAUSE_REF_HINT_RE = re.compile(
    r"\b(?P<ref>(?:Sub-?[Cc]lause|Clause|Section|Para(?:graph)?|Article|Schedule|Annexure)"
    r"\s+(?:[IVXLCDM]+|\d+(?:[.\-]\d+)*)(?:\([a-zA-Z0-9]+\))*)",
    re.IGNORECASE,
)

# Extracts a bare numeric subclause reference such as "4.2(a)" or "2.6.5(4)"
BARE_CLAUSE_REF_RE = re.compile(
    r"\b(?P<num>\d+(?:\.\d+)+(?:\([a-zA-Z0-9]+\))*)\b"
)


@dataclass
class _RawBlock:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass
class _RawPage:
    page_number: int
    page_height: float
    page_width: float
    lines: list[tuple[str, float, float]]  # (line_text, y0, y1)
    tables: list[ExtractedTable]
    image_count: int
    column_count: int
    method: ExtractionMethod
    ocr_used: bool
    ocr_engine: Optional[str]
    ocr_confidence: Optional[float]
    is_toc: bool
    readable: bool
    warnings: list[str] = field(default_factory=list)


@dataclass
class ParsedDocument:
    """Rich output of the Phase 1 document processing pipeline."""

    document_name: str
    clauses: list[TenderClause] = field(default_factory=list)
    amendments: list[AmendmentItem] = field(default_factory=list)
    tables: list[ExtractedTable] = field(default_factory=list)
    quality: DocumentExtractionQuality = field(default_factory=DocumentExtractionQuality)
    warnings: list[ExtractionWarning] = field(default_factory=list)


def _normalize_clause_id(raw_label: str) -> str:
    label = re.sub(r"\s+", " ", raw_label.strip())
    parts = label.split(" ", 1)
    if len(parts) == 2:
        prefix, ident = parts
        low = prefix.lower()
        if low in {"sub-clause", "subclause"}:
            prefix_norm = "Sub-Clause"
        elif low == "para":
            prefix_norm = "Para"
        else:
            prefix_norm = prefix.capitalize()
        return f"{prefix_norm} {ident}"
    return label


def _extract_clause_number(clause_id: str) -> str:
    """Extract e.g. '4.2(b)' from 'Clause 4.2(b)' or 'III' from 'Section III - Eligibility'."""
    s = re.sub(
        r"^(?:sub-?clause|clause|section|para(?:graph)?|article|schedule|annexure)\s+",
        "",
        clause_id.strip(),
        flags=re.IGNORECASE,
    )
    s = re.split(r"\s+[-–—:]\s+", s, maxsplit=1)[0].strip()
    return s


def _infer_parent_clause_id(clause_id: str) -> Optional[str]:
    """Infer hierarchical parent clause ID, e.g. 'Clause 4.2(a)' -> 'Clause 4.2'."""
    m_sub = re.match(r"^(?P<base>(?:Sub-?Clause|Clause|Section|Para)\s+\d+(?:\.\d+)*)\([a-zA-Z0-9]+\)$", clause_id)
    if m_sub:
        return m_sub.group("base")
    m_num = re.match(r"^(?P<prefix>(?:Sub-?Clause|Clause|Section|Para)\s+)(?P<nums>\d+(?:\.\d+)+)$", clause_id)
    if m_num:
        parts = m_num.group("nums").split(".")
        if len(parts) >= 2:
            parent_nums = ".".join(parts[:-1])
            return f"{m_num.group('prefix')}{parent_nums}"
    return None


def _normalize_margin_line(text: str) -> str:
    s = re.sub(r"\d+", "#", text.strip().lower())
    s = re.sub(r"\s+", " ", s)
    return s


def _order_blocks_multicolumn(
    blocks: list[_RawBlock],
    page_width: float,
) -> tuple[list[_RawBlock], int]:
    """
    Detect 2- or 3-column layouts from block x-coordinates and return blocks sorted
    in natural reading order (full-width header -> left column -> right column -> footer).
    """
    if len(blocks) < 4 or page_width <= 0:
        return sorted(blocks, key=lambda b: (round(b.y0, 1), round(b.x0, 1))), 1

    mid = page_width / 2.0
    full_width: list[_RawBlock] = []
    left_col: list[_RawBlock] = []
    right_col: list[_RawBlock] = []

    for b in blocks:
        bw = b.x1 - b.x0
        if bw > page_width * 0.62:
            full_width.append(b)
        elif b.x1 <= mid + page_width * 0.04:
            left_col.append(b)
        elif b.x0 >= mid - page_width * 0.04:
            right_col.append(b)
        else:
            # Block crosses the center gutter -> treat as full-width
            full_width.append(b)

    # Confirm genuine 2-column layout: multiple blocks in both columns with vertical overlap
    if len(left_col) >= 2 and len(right_col) >= 2:
        l_min, l_max = min(b.y0 for b in left_col), max(b.y1 for b in left_col)
        r_min, r_max = min(b.y0 for b in right_col), max(b.y1 for b in right_col)
        vertical_overlap = min(l_max, r_max) - max(l_min, r_min)
        if vertical_overlap > 25:
            col_top = min(l_min, r_min)
            col_bottom = max(l_max, r_max)
            top_full = sorted([b for b in full_width if b.y1 <= col_top + 10], key=lambda b: (b.y0, b.x0))
            mid_full = sorted(
                [b for b in full_width if b.y1 > col_top + 10 and b.y0 < col_bottom - 10],
                key=lambda b: (b.y0, b.x0),
            )
            bot_full = sorted([b for b in full_width if b.y0 >= col_bottom - 10], key=lambda b: (b.y0, b.x0))

            left_sorted = sorted(left_col, key=lambda b: (b.y0, b.x0))
            right_sorted = sorted(right_col, key=lambda b: (b.y0, b.x0))

            # Optional 3-column check inside narrow blocks
            col_count = 2
            narrow = [b for b in left_col + right_col if (b.x1 - b.x0) < page_width * 0.36]
            if len(narrow) >= 6:
                xs = sorted((b.x0 + b.x1) / 2.0 for b in narrow)
                c1 = sum(1 for x in xs if x < page_width / 3.0)
                c2 = sum(1 for x in xs if page_width / 3.0 <= x < 2.0 * page_width / 3.0)
                c3 = sum(1 for x in xs if x >= 2.0 * page_width / 3.0)
                if c1 >= 2 and c2 >= 2 and c3 >= 2:
                    col_count = 3
                    col1 = sorted([b for b in narrow if (b.x0 + b.x1) / 2.0 < page_width / 3.0], key=lambda b: b.y0)
                    col2 = sorted(
                        [b for b in narrow if page_width / 3.0 <= (b.x0 + b.x1) / 2.0 < 2.0 * page_width / 3.0],
                        key=lambda b: b.y0,
                    )
                    col3 = sorted([b for b in narrow if (b.x0 + b.x1) / 2.0 >= 2.0 * page_width / 3.0], key=lambda b: b.y0)
                    other = [b for b in blocks if b not in narrow and b not in top_full and b not in bot_full]
                    return top_full + col1 + col2 + col3 + sorted(other, key=lambda b: (b.y0, b.x0)) + bot_full, col_count

            return top_full + left_sorted + right_sorted + mid_full + bot_full, col_count

    return sorted(blocks, key=lambda b: (round(b.y0, 1), round(b.x0, 1))), 1


def _strip_repeated_headers_footers(raw_pages: list[_RawPage]) -> dict[int, int]:
    """
    Remove standalone page numbers and headers/footers repeated across pages in top/bottom
    margin bands. Returns {page_number: removed_count}.
    """
    removed_counts: dict[int, int] = {p.page_number: 0 for p in raw_pages}
    total_pages = len(raw_pages)

    repeated_margins: set[str] = set()
    if total_pages >= 2:
        margin_counter: Counter[str] = Counter()
        for p in raw_pages:
            seen_on_page: set[str] = set()
            top_cutoff = p.page_height * 0.12 if p.page_height > 0 else 95.0
            bot_cutoff = p.page_height * 0.88 if p.page_height > 0 else 700.0
            for txt, y0, y1 in p.lines:
                clean = txt.strip()
                if not clean or len(clean) > 120:
                    continue
                if y0 <= top_cutoff or y1 >= bot_cutoff:
                    norm = _normalize_margin_line(clean)
                    if len(norm) >= 4:
                        seen_on_page.add(norm)
            for norm in seen_on_page:
                margin_counter[norm] += 1

        # Require >= 2 pages and >= 50% of document pages (at least 3 occurrences on large docs)
        threshold = 2 if total_pages <= 3 else max(3, int(total_pages * 0.5))
        repeated_margins = {k for k, count in margin_counter.items() if count >= threshold}

    for p in raw_pages:
        top_cutoff = p.page_height * 0.12 if p.page_height > 0 else 95.0
        bot_cutoff = p.page_height * 0.88 if p.page_height > 0 else 700.0
        filtered: list[tuple[str, float, float]] = []
        for txt, y0, y1 in p.lines:
            clean = txt.strip()
            if not clean:
                continue
            in_margin = (y0 <= top_cutoff or y1 >= bot_cutoff) or p.method == "ocr"
            if in_margin and PAGE_MARKER_RE.match(clean):
                removed_counts[p.page_number] += 1
                continue
            if in_margin and repeated_margins and _normalize_margin_line(clean) in repeated_margins:
                removed_counts[p.page_number] += 1
                continue
            filtered.append((txt, y0, y1))
        p.lines = filtered

    return removed_counts


def _is_toc_page(lines: list[tuple[str, float, float]]) -> bool:
    if not lines:
        return False
    texts = [t.strip() for t, _, _ in lines if t.strip()]
    if not texts:
        return False
    joined_head = " ".join(texts[:6]).lower()
    has_toc_title = "table of contents" in joined_head or (len(texts) > 3 and texts[0].lower() == "contents")
    dot_leader_count = sum(1 for t in texts if TOC_LINE_RE.search(t))
    return dot_leader_count >= 3 or (has_toc_title and dot_leader_count >= 1)


def _extract_tender_id(raw_pages: list[_RawPage]) -> Optional[str]:
    for p in raw_pages[:3]:
        text = "\n".join(t for t, _, _ in p.lines)
        m = TENDER_ID_RE.search(text)
        if m:
            return m.group(1).rstrip(".,;:)")
    return None


def _extract_raw_pages(
    pdf_bytes: bytes,
    document_name: str = "",
    enable_ocr: bool = True,
    ocr_backend: Optional[OcrBackend] = None,
    ocr_dpi: int = 200,
    extract_tables: bool = True,
) -> tuple[list[_RawPage], list[ExtractionWarning]]:
    """Open PDF with PyMuPDF and extract layout-aware text, tables, and OCR fallback."""
    if not pdf_bytes:
        raise ValueError("PDF file is empty.")
    if pdf_bytes.startswith(b"version https://git-lfs.github.com/spec/v1"):
        raise ValueError("File is a Git LFS pointer stub rather than an actual PDF document.")

    raw_pages: list[_RawPage] = []
    doc_warnings: list[ExtractionWarning] = []
    resolved_ocr = ocr_backend if ocr_backend is not None else (get_ocr_backend() if enable_ocr else None)

    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        if doc.is_encrypted:
            raise ValueError("PDF is password-protected or encrypted.")
        if doc.page_count == 0:
            doc_warnings.append(
                ExtractionWarning(
                    code="EMPTY_DOCUMENT",
                    severity="error",
                    message="The PDF contains zero pages.",
                )
            )
            return raw_pages, doc_warnings

        for page_idx in range(doc.page_count):
            page_num = page_idx + 1
            page = doc[page_idx]
            page_w = float(page.rect.width)
            page_h = float(page.rect.height)
            image_count = len(page.get_images(full=False))
            page_warnings: list[str] = []

            # 1. Extract structured tables first so we avoid duplicating their cells as prose
            tables: list[ExtractedTable] = []
            if extract_tables:
                tables = extract_tables_from_page(
                    page,
                    page_number=page_num,
                    document_name=document_name,
                )

            # 2. Extract positioned text blocks
            raw_blocks_data = page.get_text("blocks") or []
            text_blocks: list[_RawBlock] = []
            for blk in raw_blocks_data:
                if len(blk) < 7 or blk[6] != 0:  # type 0 = text block
                    continue
                bx0, by0, bx1, by1, btext = float(blk[0]), float(blk[1]), float(blk[2]), float(blk[3]), str(blk[4])
                if not btext.strip():
                    continue
                if tables and block_overlaps_table((bx0, by0, bx1, by1), tables):
                    continue
                text_blocks.append(_RawBlock(x0=bx0, y0=by0, x1=bx1, y1=by1, text=btext))

            # 3. Order blocks respecting multi-column layouts
            ordered_blocks, col_count = _order_blocks_multicolumn(text_blocks, page_w)

            lines: list[tuple[str, float, float]] = []
            for blk in ordered_blocks:
                blk_lines = [ln.strip() for ln in blk.text.splitlines() if ln.strip()]
                if not blk_lines:
                    continue
                step = (blk.y1 - blk.y0) / max(len(blk_lines), 1)
                for li, ln in enumerate(blk_lines):
                    lines.append((ln, blk.y0 + li * step, blk.y0 + (li + 1) * step))

            native_text = "\n".join(t for t, _, _ in lines).strip()
            total_native_chars = len(native_text) + sum(len(t.markdown_text) for t in tables)

            method: ExtractionMethod = "native"
            ocr_used = False
            ocr_engine: Optional[str] = None
            ocr_confidence: Optional[float] = None
            readable = total_native_chars >= MIN_READABLE_TEXT_CHARS or bool(tables)

            # 4. Trigger OCR fallback only for sparse/scanned pages (never fabricate text)
            if total_native_chars < MIN_READABLE_TEXT_CHARS and not tables:
                if enable_ocr and (image_count > 0 or total_native_chars == 0):
                    if resolved_ocr is not None and resolved_ocr.available:
                        ocr_res = ocr_pdf_page(page, backend=resolved_ocr, dpi=ocr_dpi)
                        ocr_engine = ocr_res.engine
                        ocr_confidence = ocr_res.confidence
                        if ocr_res.success and ocr_res.text.strip():
                            ocr_used = True
                            method = "hybrid" if native_text else "ocr"
                            ocr_lines = [ln.strip() for ln in ocr_res.text.splitlines() if ln.strip()]
                            lines = [(ln, page_h * 0.5, page_h * 0.5) for ln in ocr_lines]
                            readable = True
                            page_warnings.extend(ocr_res.warnings)
                            for w in ocr_res.warnings:
                                doc_warnings.append(
                                    ExtractionWarning(
                                        code="OCR_LOW_CONFIDENCE",
                                        severity="warning",
                                        message=w,
                                        page_number=page_num,
                                    )
                                )
                        else:
                            method = "unreadable"
                            readable = False
                            msg = ocr_res.error or f"OCR found no readable text on page {page_num}."
                            page_warnings.append(msg)
                            doc_warnings.append(
                                ExtractionWarning(
                                    code="OCR_FAILED",
                                    severity="error",
                                    message=f"Page {page_num}: {msg}",
                                    page_number=page_num,
                                )
                            )
                    else:
                        method = "unreadable"
                        readable = False
                        reason = (
                            f"Page {page_num} appears scanned or image-only ({image_count} image(s), "
                            f"{total_native_chars} selectable chars), and no OCR engine is installed."
                        )
                        page_warnings.append(reason)
                        doc_warnings.append(
                            ExtractionWarning(
                                code="OCR_UNAVAILABLE",
                                severity="warning",
                                message=reason,
                                page_number=page_num,
                            )
                        )
                else:
                    method = "unreadable"
                    readable = False
                    reason = (
                        f"Page {page_num} has insufficient extractable text "
                        f"({total_native_chars} chars, {image_count} image(s))."
                    )
                    page_warnings.append(reason)
                    doc_warnings.append(
                        ExtractionWarning(
                            code="MISSING_TEXT",
                            severity="warning",
                            message=reason,
                            page_number=page_num,
                        )
                    )

            elif tables and not native_text:
                method = "table"

            if col_count > 1:
                doc_warnings.append(
                    ExtractionWarning(
                        code="MULTI_COLUMN_LAYOUT",
                        severity="info",
                        message=f"Page {page_num} detected as {col_count}-column layout; reading order reordered.",
                        page_number=page_num,
                    )
                )

            raw_pages.append(
                _RawPage(
                    page_number=page_num,
                    page_height=page_h,
                    page_width=page_w,
                    lines=lines,
                    tables=tables,
                    image_count=image_count,
                    column_count=col_count,
                    method=method,
                    ocr_used=ocr_used,
                    ocr_engine=ocr_engine,
                    ocr_confidence=ocr_confidence,
                    is_toc=_is_toc_page(lines),
                    readable=readable,
                    warnings=page_warnings,
                )
            )

    return raw_pages, doc_warnings


def _compute_quality(
    raw_pages: list[_RawPage],
    removed_counts: dict[int, int],
    clauses: list[TenderClause],
    tables: list[ExtractedTable],
    warnings: list[ExtractionWarning],
    ocr_enabled: bool,
    tender_id_detected: Optional[str] = None,
    amendment_count: int = 0,
) -> DocumentExtractionQuality:
    total = len(raw_pages)
    readable_pages = sum(1 for p in raw_pages if p.readable)
    unreadable = [p.page_number for p in raw_pages if not p.readable]
    ocr_pages = [p.page_number for p in raw_pages if p.ocr_used]
    multi_col = [p.page_number for p in raw_pages if p.column_count > 1]
    toc_pages = [p.page_number for p in raw_pages if p.is_toc]
    total_removed = sum(removed_counts.values())

    table_cats: dict[str, int] = {}
    for t in tables:
        table_cats[t.category] = table_cats.get(t.category, 0) + 1

    multi_page_clauses = sum(1 for c in clauses if len(c.page_numbers) > 1 or c.is_continuation)

    # Determine honest OCR status
    has_ocr_unavailable = any(w.code == "OCR_UNAVAILABLE" for w in warnings)
    has_ocr_failed = any(w.code == "OCR_FAILED" for w in warnings)
    ocr_engines = sorted({p.ocr_engine for p in raw_pages if p.ocr_engine})
    ocr_engine = ocr_engines[0] if ocr_engines else None

    if ocr_pages and not unreadable:
        ocr_status: OcrStatus = "completed"
    elif ocr_pages and unreadable:
        ocr_status = "partial"
    elif has_ocr_unavailable:
        ocr_status = "unavailable"
    elif has_ocr_failed:
        ocr_status = "failed"
    else:
        ocr_status = "not_needed" if ocr_enabled or not unreadable else "unavailable"

    # Compute transparent 0-100 quality score
    if total == 0:
        score = 0
    else:
        ratio = readable_pages / total
        score = int(round(ratio * 100))
        low_conf_ocr = sum(1 for w in warnings if w.code == "OCR_LOW_CONFIDENCE")
        score -= round(8 * low_conf_ocr / total)
        if unreadable:
            score -= min(15, len(unreadable) * 5)
        if not clauses and not amendment_count and total > 0:
            score = min(score, 25)
        score = max(0, min(100, score))

    if unreadable and readable_pages == 0:
        status: QualityStatus = "POOR"
    elif unreadable:
        status = "INCOMPLETE"
    elif score >= 85:
        status = "GOOD"
    elif score >= 60:
        status = "FAIR"
    else:
        status = "POOR"

    page_infos = [
        PageExtractionInfo(
            page_number=p.page_number,
            text_length=sum(len(t) for t, _, _ in p.lines) + sum(len(t.markdown_text) for t in p.tables),
            image_count=p.image_count,
            column_count=p.column_count,
            method=p.method,
            ocr_used=p.ocr_used,
            ocr_engine=p.ocr_engine,
            ocr_confidence=p.ocr_confidence,
            table_count=len(p.tables),
            headers_footers_removed=removed_counts.get(p.page_number, 0),
            is_toc=p.is_toc,
            readable=p.readable,
            warnings=p.warnings,
        )
        for p in raw_pages
    ]

    return DocumentExtractionQuality(
        score=score,
        status=status,
        total_pages=total,
        readable_pages=readable_pages,
        unreadable_pages=unreadable,
        ocr_pages=ocr_pages,
        ocr_status=ocr_status,
        ocr_engine=ocr_engine,
        multi_column_pages=multi_col,
        tables_extracted=len(tables),
        table_categories=table_cats,
        headers_footers_removed=total_removed,
        toc_pages_skipped=toc_pages,
        clauses_extracted=len(clauses),
        multi_page_clauses=multi_page_clauses,
        tender_id_detected=tender_id_detected,
        warnings=warnings,
        pages=page_infos,
    )


def _deduplicate_clause_ids(clauses: list[TenderClause]) -> None:
    seen_counts: dict[str, int] = {}
    for c in clauses:
        count = seen_counts.get(c.clause_id, 0) + 1
        seen_counts[c.clause_id] = count
        if count > 1:
            c.clause_id = f"{c.clause_id} (Part {count})"


def _parse_clauses_from_raw_pages(
    raw_pages: list[_RawPage],
    document_name: str = "",
) -> list[TenderClause]:
    clauses: list[TenderClause] = []
    current_id: Optional[str] = None
    current_title: str = ""
    current_section_heading: str = ""
    current_page: int = 1
    current_pages: list[int] = []
    current_lines: list[str] = []
    current_tables: list[ExtractedTable] = []
    current_methods: set[ExtractionMethod] = set()
    current_ocr_confs: list[float] = []

    def flush() -> None:
        nonlocal current_id, current_title, current_lines, current_tables
        nonlocal current_pages, current_methods, current_ocr_confs
        body = "\n".join(line for line in current_lines).strip()
        if current_tables:
            table_md = "\n\n".join(t.markdown_text for t in current_tables if t.markdown_text)
            if table_md:
                body = f"{body}\n\n{table_md}".strip() if body else table_md
        if current_id and body:
            pages_sorted = sorted(set(current_pages)) if current_pages else [current_page]
            method: ExtractionMethod = (
                "hybrid"
                if ("ocr" in current_methods and "native" in current_methods)
                else ("ocr" if "ocr" in current_methods else ("table" if current_methods == {"table"} else "native"))
            )
            avg_conf = (
                round(sum(current_ocr_confs) / len(current_ocr_confs), 3)
                if current_ocr_confs
                else None
            )
            section_heading = current_section_heading or current_title
            clauses.append(
                TenderClause(
                    clause_id=current_id,
                    title=current_title.strip(),
                    text=body,
                    page_number=pages_sorted[0],
                    document_name=document_name,
                    clause_number=_extract_clause_number(current_id),
                    section_heading=section_heading.strip(),
                    parent_clause_id=_infer_parent_clause_id(current_id),
                    original_text=body,
                    page_numbers=pages_sorted,
                    end_page_number=pages_sorted[-1],
                    extraction_method=method,
                    ocr_confidence=avg_conf,
                    tables=list(current_tables),
                    is_continuation=len(pages_sorted) > 1,
                )
            )
        current_lines = []
        current_tables = []
        current_pages = []
        current_methods = set()
        current_ocr_confs = []

    def track_page(page_obj: _RawPage) -> None:
        if page_obj.page_number not in current_pages:
            current_pages.append(page_obj.page_number)
        current_methods.add(page_obj.method)
        if page_obj.ocr_confidence is not None:
            current_ocr_confs.append(page_obj.ocr_confidence)

    for page_obj in raw_pages:
        if not page_obj.readable or page_obj.is_toc:
            continue

        page_num = page_obj.page_number
        if page_obj.ocr_engine == "pymupdf_tesseract" and current_lines:
            flush()
            current_id = None
            current_title = current_section_heading = ""
        for line, _, _ in page_obj.lines:
            clean = line.strip()
            if not clean:
                continue

            m_exp = EXPLICIT_CLAUSE_RE.match(clean)
            if m_exp:
                flush()
                raw_label = m_exp.group("label")
                title = (m_exp.group("title") or "").strip()
                rest = (m_exp.group("rest") or "").strip()
                if title and len(title) > 70 and "." in title:
                    current_title = title.split(".", 1)[0][:70]
                    body_start = f"{title} {rest}".strip()
                else:
                    current_title = title
                    body_start = rest
                current_id = _normalize_clause_id(raw_label)
                if current_title and raw_label.lower().startswith("section"):
                    current_section_heading = f"{current_id} - {current_title}".strip(" -")
                    if len(current_title) <= 45 and not body_start:
                        current_id = f"{current_id} - {current_title}"
                elif raw_label.lower().startswith(("section", "schedule", "annexure")):
                    current_section_heading = current_id
                current_page = page_num
                track_page(page_obj)
                current_lines = (
                    [clean]
                    if not body_start
                    else [f"{current_id}: {current_title}".strip(": "), body_start]
                )
                current_lines = [l for l in current_lines if l]
                continue

            m_num = NUMERIC_CLAUSE_RE.match(clean)
            if m_num:
                flush()
                num = m_num.group("num")
                title = (m_num.group("title") or "").strip()
                current_id = f"Clause {num}"
                current_title = title[:80] if len(title) <= 80 else title.split(".", 1)[0][:80]
                current_page = page_num
                track_page(page_obj)
                current_lines = [clean]
                continue

            m_top = TOP_LEVEL_CLAUSE_RE.match(clean)
            if m_top and not clean.endswith("."):
                flush()
                num = m_top.group("num")
                title = m_top.group("title").strip()
                current_id = f"Section {num} - {title}"
                current_title = title
                current_section_heading = title
                current_page = page_num
                track_page(page_obj)
                current_lines = [clean]
                continue

            m_caps = CAPS_HEADER_RE.match(clean)
            if m_caps and len(clean.split()) <= 6:
                flush()
                header = m_caps.group("header").title()
                current_id = f"Section - {header}"
                current_title = header
                current_section_heading = header
                current_page = page_num
                track_page(page_obj)
                current_lines = [clean]
                continue

            if current_id is None:
                current_id = f"Section - Page {page_num} Preamble"
                current_title = "Preamble"
                current_page = page_num
            track_page(page_obj)
            current_lines.append(clean)

        # Attach structured tables extracted from this page
        for tbl in page_obj.tables:
            tbl.section_heading = tbl.section_heading or current_section_heading or current_title
            if current_id is None:
                current_id = f"Table - {tbl.category.replace('_', ' ').title()} (Page {page_num})"
                current_title = f"{tbl.category.replace('_', ' ').title()} Table"
                current_page = page_num
            track_page(page_obj)
            current_tables.append(tbl)

    flush()
    _deduplicate_clause_ids(clauses)
    return clauses


def _extract_amendments_from_table(
    tbl: ExtractedTable,
    start_counter: int,
    document_name: str,
    extraction_method: ExtractionMethod,
    ocr_confidence: Optional[float],
) -> list[AmendmentItem]:
    """Extract row-by-row AmendmentItems from a structured corrigendum matrix table."""
    clause_idx, existing_idx, revised_idx = detect_amendment_matrix_columns(tbl.headers)
    if existing_idx is None or revised_idx is None:
        return []

    items: list[AmendmentItem] = []
    counter = start_counter
    for row in tbl.rows:
        existing = row[existing_idx].strip() if existing_idx < len(row) else ""
        revised = row[revised_idx].strip() if revised_idx < len(row) else ""
        clause_cell = row[clause_idx].strip() if (clause_idx is not None and clause_idx < len(row)) else ""
        if not existing and not revised:
            continue

        counter += 1
        combined = " | ".join(part for part in [clause_cell, f"Existing: {existing}" if existing else "", f"Revised: {revised}" if revised else ""] if part)
        hint_match = CLAUSE_REF_HINT_RE.search(clause_cell) or CLAUSE_REF_HINT_RE.search(combined)
        if hint_match:
            hint = _normalize_clause_id(hint_match.group("ref"))
        else:
            bare_match = BARE_CLAUSE_REF_RE.search(clause_cell)
            hint = f"Clause {bare_match.group('num')}" if bare_match else None

        items.append(
            AmendmentItem(
                amendment_id=f"AMD-{counter}",
                raw_text=combined,
                referenced_clause_hint=hint,
                page_number=tbl.page_number,
                document_name=document_name,
                page_numbers=[tbl.page_number],
                extraction_method=extraction_method if extraction_method != "native" else "table",
                ocr_confidence=ocr_confidence,
                source_table=tbl,
                existing_text=existing or None,
                revised_text=revised or None,
            )
        )
    return items


def _parse_amendments_from_raw_pages(
    raw_pages: list[_RawPage],
    document_name: str = "",
) -> list[AmendmentItem]:
    items: list[AmendmentItem] = []
    current_lines: list[str] = []
    current_pages: list[int] = []
    current_methods: set[ExtractionMethod] = set()
    current_confs: list[float] = []
    item_counter = 0

    def extract_hint(text: str) -> Optional[str]:
        m = CLAUSE_REF_HINT_RE.search(text)
        if m:
            return _normalize_clause_id(m.group("ref"))
        bare = BARE_CLAUSE_REF_RE.search(text)
        if bare:
            return f"Clause {bare.group('num')}"
        return None

    def flush() -> None:
        nonlocal item_counter, current_lines, current_pages, current_methods, current_confs
        text = "\n".join(current_lines).strip()
        if len(text) < 15:
            current_lines = []
            current_pages = []
            current_methods = set()
            current_confs = []
            return
        item_counter += 1
        pages_sorted = sorted(set(current_pages)) if current_pages else [1]
        method: ExtractionMethod = (
            "hybrid"
            if ("ocr" in current_methods and "native" in current_methods)
            else ("ocr" if "ocr" in current_methods else "native")
        )
        avg_conf = round(sum(current_confs) / len(current_confs), 3) if current_confs else None
        items.append(
            AmendmentItem(
                amendment_id=f"AMD-{item_counter}",
                raw_text=text,
                referenced_clause_hint=extract_hint(text),
                page_number=pages_sorted[0],
                document_name=document_name,
                page_numbers=pages_sorted,
                extraction_method=method,
                ocr_confidence=avg_conf,
            )
        )
        current_lines = []
        current_pages = []
        current_methods = set()
        current_confs = []

    for page_obj in raw_pages:
        if not page_obj.readable or page_obj.is_toc:
            continue

        # 1. Extract structured corrigendum matrix table rows first
        for tbl in page_obj.tables:
            tbl_items = _extract_amendments_from_table(
                tbl,
                start_counter=item_counter,
                document_name=document_name,
                extraction_method=page_obj.method,
                ocr_confidence=page_obj.ocr_confidence,
            )
            if tbl_items:
                flush()
                items.extend(tbl_items)
                item_counter += len(tbl_items)

        from core.form_changes import form_parts
        parts = form_parts("\n".join(line for line, _, _ in page_obj.lines))
        if parts:
            flush()
            for index, part in enumerate(parts):
                item_counter += 1
                items.append(AmendmentItem(
                    amendment_id=f"AMD-{item_counter}", raw_text=part,
                    form_field="technical_opening" if index == 0 else "note",
                    page_number=page_obj.page_number, page_numbers=[page_obj.page_number],
                    extraction_method=page_obj.method, document_name=document_name,
                    ocr_confidence=page_obj.ocr_confidence,
                ))
            continue

        # 2. Extract numbered / paragraph amendment items from page text
        for raw_line, _, _ in page_obj.lines:
            line = raw_line.strip()
            if not line:
                continue

            if TRAILING_BOILERPLATE_RE.match(line):
                flush()
                continue

            if not current_lines and re.match(
                r"^(?:CORRIGENDUM|AMENDMENT|ADDENDUM|GOVERNMENT OF|TENDER NO|DATE[:\s])",
                line,
                re.IGNORECASE,
            ) and not AMENDMENT_START_RE.match(line):
                continue

            if AMENDMENT_START_RE.match(line):
                flush()
                current_pages = [page_obj.page_number]
                current_methods = {page_obj.method}
                current_confs = [page_obj.ocr_confidence] if page_obj.ocr_confidence is not None else []
                current_lines = [line]
            else:
                if not current_lines:
                    current_pages = [page_obj.page_number]
                    current_methods = {page_obj.method}
                    current_confs = [page_obj.ocr_confidence] if page_obj.ocr_confidence is not None else []
                else:
                    if page_obj.page_number not in current_pages:
                        current_pages.append(page_obj.page_number)
                    current_methods.add(page_obj.method)
                    if page_obj.ocr_confidence is not None:
                        current_confs.append(page_obj.ocr_confidence)
                current_lines.append(line)

    flush()
    return items


# ── Public API (Rich Phase 1 Pipeline) ─────────────────────────────────────────


def parse_tender_document(
    pdf_bytes: bytes,
    document_name: str = "tender.pdf",
    enable_ocr: bool = True,
    ocr_backend: Optional[OcrBackend] = None,
    extract_tables: bool = True,
) -> ParsedDocument:
    """Full intelligent extraction pipeline for a tender PDF."""
    raw_pages, warnings = _extract_raw_pages(
        pdf_bytes,
        document_name=document_name,
        enable_ocr=enable_ocr,
        ocr_backend=ocr_backend,
        extract_tables=extract_tables,
    )
    removed_counts = _strip_repeated_headers_footers(raw_pages)
    tender_id = _extract_tender_id(raw_pages)
    clauses = _parse_clauses_from_raw_pages(raw_pages, document_name=document_name)
    all_tables = [tbl for p in raw_pages for tbl in p.tables]

    if raw_pages and not clauses:
        warnings.append(
            ExtractionWarning(
                code="NO_CLAUSES_EXTRACTED",
                severity="error",
                message="No structured clauses could be extracted from readable pages.",
            )
        )

    quality = _compute_quality(
        raw_pages=raw_pages,
        removed_counts=removed_counts,
        clauses=clauses,
        tables=all_tables,
        warnings=warnings,
        ocr_enabled=enable_ocr,
        tender_id_detected=tender_id,
    )
    return ParsedDocument(
        document_name=document_name,
        clauses=clauses,
        tables=all_tables,
        quality=quality,
        warnings=warnings,
    )


def parse_amendment_document(
    pdf_bytes: bytes,
    document_name: str = "corrigendum.pdf",
    enable_ocr: bool = True,
    ocr_backend: Optional[OcrBackend] = None,
    extract_tables: bool = True,
) -> ParsedDocument:
    """Full intelligent extraction pipeline for a corrigendum/amendment PDF."""
    raw_pages, warnings = _extract_raw_pages(
        pdf_bytes,
        document_name=document_name,
        enable_ocr=enable_ocr,
        ocr_backend=ocr_backend,
        extract_tables=extract_tables,
    )
    removed_counts = _strip_repeated_headers_footers(raw_pages)
    tender_id = _extract_tender_id(raw_pages)
    amendments = _parse_amendments_from_raw_pages(raw_pages, document_name=document_name)
    all_tables = [tbl for p in raw_pages for tbl in p.tables]

    if raw_pages and not amendments:
        warnings.append(
            ExtractionWarning(
                code="NO_AMENDMENTS_EXTRACTED",
                severity="error",
                message="No amendment items could be extracted from readable pages.",
            )
        )

    quality = _compute_quality(
        raw_pages=raw_pages,
        removed_counts=removed_counts,
        clauses=[],
        amendment_count=len(amendments),
        tables=all_tables,
        warnings=warnings,
        ocr_enabled=enable_ocr,
        tender_id_detected=tender_id,
    )
    quality.clauses_extracted = len(amendments)
    return ParsedDocument(
        document_name=document_name,
        amendments=amendments,
        tables=all_tables,
        quality=quality,
        warnings=warnings,
    )


# ── Backward-Compatible Legacy Helpers ─────────────────────────────────────────


def extract_pages_from_pdf(pdf_bytes: bytes) -> list[tuple[int, str]]:
    """Extract (1-based page_number, text) pairs from PDF bytes using PyMuPDF."""
    pages: list[tuple[int, str]] = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for idx, page in enumerate(doc, start=1):
            text = page.get_text("text") or ""
            pages.append((idx, text))
    return pages


def parse_tender_clauses_from_pages(
    pages: list[tuple[int, str]],
    document_name: str = "",
) -> list[TenderClause]:
    """Parse (page_number, text) pages into structured clause-level TenderClause objects."""
    raw_pages = [
        _RawPage(
            page_number=page_num,
            page_height=842.0,
            page_width=595.0,
            lines=[(ln, 0.0, 0.0) for ln in (page_text or "").splitlines() if ln.strip()],
            tables=[],
            image_count=0,
            column_count=1,
            method="native",
            ocr_used=False,
            ocr_engine=None,
            ocr_confidence=None,
            is_toc=False,
            readable=bool((page_text or "").strip()),
        )
        for page_num, page_text in pages
    ]
    return _parse_clauses_from_raw_pages(raw_pages, document_name=document_name)


def parse_tender_pdf(pdf_bytes: bytes, document_name: str = "tender.pdf") -> list[TenderClause]:
    return parse_tender_document(pdf_bytes, document_name=document_name).clauses


def parse_amendment_items_from_pages(
    pages: list[tuple[int, str]],
    document_name: str = "",
) -> list[AmendmentItem]:
    """Parse (page_number, text) pages of an Amendment/Corrigendum PDF into discrete items."""
    raw_pages = [
        _RawPage(
            page_number=page_num,
            page_height=842.0,
            page_width=595.0,
            lines=[(ln, 0.0, 0.0) for ln in (page_text or "").splitlines() if ln.strip()],
            tables=[],
            image_count=0,
            column_count=1,
            method="native",
            ocr_used=False,
            ocr_engine=None,
            ocr_confidence=None,
            is_toc=False,
            readable=bool((page_text or "").strip()),
        )
        for page_num, page_text in pages
    ]
    return _parse_amendments_from_raw_pages(raw_pages, document_name=document_name)


def parse_amendment_pdf(pdf_bytes: bytes, document_name: str = "corrigendum.pdf") -> list[AmendmentItem]:
    return parse_amendment_document(pdf_bytes, document_name=document_name).amendments


def generate_initial_checklist(clauses: list[TenderClause]) -> list[ChecklistItem]:
    """
    Auto-generate an initial bidder checklist from extracted tender clauses.
    Phase 6 compliance rule: every newly generated item starts as PENDING and
    AI_GENERATED. Only an explicit human reviewer can transition an item to VERIFIED.
    """
    items: list[ChecklistItem] = []
    idx = 0
    for clause in clauses:
        if "Preamble" in clause.clause_id and len(clause.text) < 80:
            continue
        idx += 1
        clean_desc = re.sub(r"\s+", " ", clause.text).strip()
        if len(clean_desc) > 260:
            clean_desc = clean_desc[:257].rstrip() + "..."

        title = clause.title or clause.clause_id
        if title == clause.clause_id:
            first_sentence = clean_desc.split(".", 1)[0][:70]
            title = f"{clause.clause_id}: {first_sentence}" if first_sentence else clause.clause_id

        items.append(
            ChecklistItem(
                item_id=f"CHK-{idx:03d}",
                title=title,
                description=clean_desc,
                linked_clause_ids=[clause.clause_id],
                status="PENDING",
                verification_source="AI_GENERATED",
            )
        )
    return items
