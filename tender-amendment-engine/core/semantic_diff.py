"""
Semantic change classification, structured old-vs-new extraction, normalization,
unchanged-clause detection, and token-level diff highlighting.

Works deterministically without an LLM key and also validates/enriches LLM outputs
so structured fields (numerical values, dates, units, FY windows, direction, category)
are always reliable and evidence-backed.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from core.models import (
    AmendmentItem,
    ChangeCategory,
    ChangeDirection,
    ChangeType,
    DiffSegment,
    TenderClause,
)

# ── Normalization Tables ───────────────────────────────────────────────────────

_CURRENCY_UNITS = {
    "crore": 1e7,
    "crores": 1e7,
    "cr": 1e7,
    "lakh": 1e5,
    "lakhs": 1e5,
    "lac": 1e5,
    "lacs": 1e5,
    "million": 1e6,
    "m": 1e6,
    "thousand": 1e3,
    "k": 1e3,
}

_DATE_PATTERN = re.compile(
    r"\b(?P<d>\d{1,2})[\s/\-.]*"
    r"(?P<m>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|\d{1,2})[\s/\-.]*"
    r"(?P<y>\d{4})\b",
    re.IGNORECASE,
)

_TIME_SUFFIX_RE = re.compile(r"(?:\s+at)?\s+(\d{1,2}:\d{2}(?:\s*(?:IST|AM|PM|hrs))?)", re.IGNORECASE)

_FY_PATTERN = re.compile(
    r"\b(?:FY\s*)?((?:20)?\d{2})\s*[-\u2013/]\s*((?:20)?\d{2})\b",
    re.IGNORECASE,
)

_CURRENCY_NUM_RE = re.compile(
    r"(?:INR|Rs\.?|₹|USD|\$)\s*([\d,]+(?:\.\d+)?)\s*(crores?|cr\.?|lakhs?|lacs?|million|thousand)?",
    re.IGNORECASE,
)

_UNIT_NUM_RE = re.compile(
    r"\b([\d,]+(?:\.\d+)?)\s*(%|percent|days?|months?|years?|weeks?|hours?|hrs?|MW|MWh|kW|kWh|cycles?)\b",
    re.IGNORECASE,
)

_MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_CATEGORY_TO_LEGACY: dict[ChangeCategory, ChangeType] = {
    "ADDED": "ADDED",
    "DELETED": "DELETED",
    "CLARIFIED": "CLARIFIED",
    "MODIFIED": "MODIFIED",
    "REPLACED": "MODIFIED",
    "NUMERICAL_CHANGE": "MODIFIED",
    "DEADLINE_CHANGE": "MODIFIED",
    "ELIGIBILITY_CHANGE": "MODIFIED",
    "FINANCIAL_CHANGE": "MODIFIED",
    "TECHNICAL_CHANGE": "MODIFIED",
    "UNCHANGED": "CLARIFIED",
}


@dataclass
class StructuredChangeDetail:
    change_category: ChangeCategory
    legacy_change_type: ChangeType
    changed_parameter: Optional[str] = None
    old_requirement: str = ""
    new_requirement: str = ""
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    old_numerical_value: Optional[float] = None
    new_numerical_value: Optional[float] = None
    old_date: Optional[str] = None
    new_date: Optional[str] = None
    date_kind: Optional[str] = None
    unit: Optional[str] = None
    financial_years_old: list[str] = field(default_factory=list)
    financial_years_new: list[str] = field(default_factory=list)
    change_direction: ChangeDirection = "UNKNOWN"
    impact_explanation: str = ""
    delta_summary: str = ""
    action_required: str = ""
    is_unchanged: bool = False
    old_value_conflict: bool = False


def map_category_to_legacy(category: ChangeCategory) -> ChangeType:
    return _CATEGORY_TO_LEGACY.get(category, "MODIFIED")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _parse_float(raw: str) -> Optional[float]:
    try:
        return float(raw.replace(",", "").strip())
    except Exception:
        return None


def _normalize_fy_token(a: str, b: str) -> str:
    aa = a[-2:]
    bb = b[-2:]
    return f"FY 20{aa}-{bb}"


def extract_financial_years(text: str) -> list[str]:
    """Extract sorted, deduplicated normalized financial-year tokens (e.g. 'FY 2023-24')."""
    years: list[str] = []
    for m in _FY_PATTERN.finditer(text or ""):
        a, b = m.group(1), m.group(2)
        ai, bi = int(a[-2:]), int(b[-2:])
        # Only accept consecutive financial year pairs like 15-16, 2023-24
        if (bi - ai) == 1:
            fy = _normalize_fy_token(a, b)
            if fy not in years:
                years.append(fy)
    return sorted(years)


def parse_date_obj(date_str: str) -> Optional[datetime]:
    m = _DATE_PATTERN.search(date_str or "")
    if not m:
        return None
    day = int(m.group("d"))
    raw_m = m.group("m").lower()
    month = int(raw_m) if raw_m.isdigit() else _MONTH_MAP.get(raw_m[:3], 0)
    year = int(m.group("y"))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    try:
        return datetime(year, month, day)
    except ValueError:
        return None


def extract_dates(text: str) -> list[str]:
    """Extract date strings (preserving optional time suffix like '17:00 IST')."""
    results: list[str] = []
    for m in _DATE_PATTERN.finditer(text or ""):
        raw = m.group(0).strip()
        tail = text[m.end() : m.end() + 18]
        tm = _TIME_SUFFIX_RE.match(tail)
        if tm:
            raw = f"{raw} {tm.group(1).strip()}"
        if raw not in results:
            results.append(raw)
    return results


def detect_date_kind(text: str) -> Optional[str]:
    low = (text or "").lower()
    if any(k in low for k in ("bid opening", "technical opening", "opened on", "opening of bid", "opening date")):
        if any(k in low for k in ("submission", "closing", "due date", "last date")) and "opened" not in low:
            return "submission_closing"
        return "bid_opening"
    if any(k in low for k in ("submission", "closing", "due date", "last date", "uploaded on or before", "bid deadline")):
        return "submission_closing"
    if "pre-bid" in low or "pre bid" in low:
        return "pre_bid_meeting"
    return None


def parse_number_and_unit(text: str) -> tuple[Optional[float], Optional[str], Optional[float]]:
    """
    Return (display_number, unit_label, normalized_comparable_number).
    Currency values normalize to INR base units (e.g. 'INR 5 Crore' -> (5.0, 'Crore', 50_000_000.0)).
    """
    if not text:
        return None, None, None
    mc = _CURRENCY_NUM_RE.search(text)
    if mc:
        num = _parse_float(mc.group(1))
        raw_unit = (mc.group(2) or "").rstrip(".").strip()
        if num is not None:
            mult = _CURRENCY_UNITS.get(raw_unit.lower(), 1.0)
            unit_norm = (
                "Crore"
                if raw_unit.lower().startswith("cr")
                else ("Lakh" if raw_unit.lower().startswith(("lakh", "lac")) else (raw_unit or "INR"))
            )
            prefix = "USD" if ("usd" in mc.group(0).lower() or "$" in mc.group(0)) else "INR"
            label = f"{prefix} {unit_norm}".strip() if unit_norm != "INR" else "INR"
            return num, label, num * mult

    mu = _UNIT_NUM_RE.search(text)
    if mu:
        num = _parse_float(mu.group(1))
        unit = mu.group(2).strip()
        if num is not None:
            ul = unit.lower()
            mult = 1.0
            if ul.startswith("month"):
                mult = 30.0
            elif ul.startswith("year"):
                mult = 365.0
            elif ul.startswith("week"):
                mult = 7.0
            return num, unit, num * mult

    # Plain number fallback
    mp = re.search(r"\b(\d+(?:,\d+)*(?:\.\d+)?)\b", text)
    if mp:
        num = _parse_float(mp.group(1))
        return num, None, num
    return None, None, None


def infer_changed_parameter(text: str, date_kind: Optional[str] = None) -> Optional[str]:
    low = (text or "").lower()
    if date_kind == "bid_opening":
        return "Bid Opening Date"
    if date_kind == "submission_closing" or any(k in low for k in ("submission deadline", "last date for submission", "closing date")):
        return "Bid Submission Deadline"
    if "bank guarantee" in low and "validity" in low:
        return "Bank Guarantee Validity"
    if "earnest money" in low or re.search(r"\bemd\b", low):
        if "validity" in low:
            return "EMD Bank Guarantee Validity"
        return "Earnest Money Deposit (EMD)"
    if "performance bank guarantee" in low or re.search(r"\bpbg\b", low) or "performance security" in low:
        return "Performance Bank Guarantee (PBG)"
    if "bid validity" in low or "validity of bid" in low or "bids shall remain valid" in low:
        return "Bid Validity Period"
    if "turnover" in low:
        return "Minimum Annual Turnover"
    if "net worth" in low:
        return "Minimum Net Worth"
    if "round trip efficiency" in low or re.search(r"\brte\b", low):
        return "Round Trip Efficiency (RTE)"
    if "grid-forming" in low or "grid forming" in low or re.search(r"\bgfm\b", low):
        return "Grid-Forming (GFM) Capability"
    if "similar work" in low or "experience" in low or "commissioned" in low:
        return "Prior Experience / Similar Work"
    if "liquidated damages" in low or re.search(r"\bld\b", low):
        return "Liquidated Damages"
    if "cybersecurity" in low or "iec 62443" in low:
        return "Cybersecurity Compliance"
    if "warranty" in low:
        return "Warranty Period"
    if "tender fee" in low or "processing fee" in low:
        return "Tender / Processing Fee"
    if "annexure" in low:
        return "Annexure Format / Requirement"
    return None


def _compare_numeric_direction(
    old_norm: Optional[float],
    new_norm: Optional[float],
    unit: Optional[str],
) -> ChangeDirection:
    if old_norm is None or new_norm is None:
        return "UNKNOWN"
    if abs(new_norm - old_norm) < 1e-9:
        return "UNCHANGED"
    is_duration = bool(unit and any(u in unit.lower() for u in ("day", "month", "year", "week", "hour")))
    if new_norm > old_norm:
        return "EXTENDED" if is_duration else "INCREASED"
    return "SHORTENED" if is_duration else "DECREASED"


def _detect_modality_shift(old_text: str, new_text: str) -> Optional[ChangeDirection]:
    ol = (old_text or "").lower()
    nl = (new_text or "").lower()
    if (
        ("preferred" in ol or "optional" in ol or "desirable" in ol or "not mandatory" in ol)
        and ("mandatory" in nl or "compulsory" in nl or "required" in nl or "shall now be mandatory" in nl)
    ):
        return "STRICTER"
    if ("instead of optional" in nl or "instead of preferred" in nl) and "mandatory" in nl:
        return "STRICTER"
    if ("mandatory" in ol or "compulsory" in ol) and ("optional" in nl or "waived" in nl or "preferred" in nl):
        return "RELAXED"
    if "instead of mandatory" in nl and ("optional" in nl or "preferred" in nl):
        return "RELAXED"
    return None


def _is_effectively_unchanged(old_text: str, new_text: str, amd_item: AmendmentItem) -> bool:
    """Detect amendments that restate the original requirement with no material change."""
    if not old_text or not new_text:
        return False
    low = new_text.lower()
    if any(
        phrase in low
        for phrase in (
            "no change",
            "remains unchanged",
            "shall remain unchanged",
            "same as original",
            "unchanged",
        )
    ):
        # Make sure no other field changed in the same sentence (e.g. "financial years are unchanged" alongside turnover change)
        if re.search(r"\b(?:increased|reduced|extended|revised|changed|replaced|mandatory|optional|read as)\b", low):
            return False
        if re.search(r"\bfrom\s+.+\s+to\s+", low):
            return False
        return True

    # If amendment is a table matrix with identical normalized existing vs. revised cells
    if amd_item.existing_text and amd_item.revised_text:
        e_norm = re.sub(r"\s+", " ", amd_item.existing_text.strip().lower()).rstrip(".")
        r_norm = re.sub(r"\s+", " ", amd_item.revised_text.strip().lower()).rstrip(".")
        if e_norm and e_norm == r_norm:
            return True

    # Strip clause label / amendment heading prefix and compare content tokens
    def strip_prefix(t: str) -> str:
        t = re.sub(
            r"^\s*(?:amendment|corrigendum|addendum|item|clause|sub-?clause|section)\s+[A-Za-z0-9.()\-]+[:\-–—.\s]*",
            "",
            t,
            flags=re.IGNORECASE,
        )
        return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()

    old_clean = strip_prefix(old_text)
    new_clean = strip_prefix(new_text)
    if old_clean and new_clean and old_clean == new_clean:
        return True
    if old_clean and new_clean:
        ratio = difflib.SequenceMatcher(None, old_clean, new_clean).ratio()
        if ratio >= 0.96:
            return True
    return False


def _extract_old_new_pair(old_text: str, new_text: str, amd_item: AmendmentItem) -> tuple[Optional[str], Optional[str], str]:
    """
    Extract (old_value, new_value, extraction_pattern).
    extraction_pattern is one of: 'table_matrix' | 'from_to' | 'in_place_of' | 'read_as' | 'date_pair' | 'qty_pair' | 'none'.
    """
    if amd_item.existing_text and amd_item.revised_text:
        return amd_item.existing_text.strip(), amd_item.revised_text.strip(), "table_matrix"

    clean_new = _clean(new_text)

    # Pattern 1: "from X to Y"
    m_ft = re.search(
        r"(?:increased|extended|reduced|revised|changed|amended)?\s*\bfrom\s+"
        r"([A-Za-z0-9.,:/\-\s₹$%]{2,50}?)\s+\bto\s+"
        r"([A-Za-z0-9.,:/\-\s₹$%]{2,50}?)(?=\s+(?:from|beyond|instead|and\s+\w+\s+is|on\s+the)|[.;,](?:\s|$)|$)",
        clean_new,
        re.IGNORECASE,
    )
    if m_ft:
        return m_ft.group(1).strip(), m_ft.group(2).strip(), "from_to"

    # Pattern 2: "X in place of Y"
    m_ipo = re.search(
        r"(?:shall\s+be|is\s+now|is\s+revised\s+to|is|are|on)\s+[\"']?([^\"'.;]{2,80}?)[\"']?\s*,?\s*in\s+place\s+of\s+[\"']?([^\"'.;]{2,80}?)[\"']?(?:[.;]|$)",
        clean_new,
        re.IGNORECASE,
    )
    if m_ipo:
        return m_ipo.group(2).strip(), m_ipo.group(1).strip(), "in_place_of"

    # Pattern 3: "read as X instead of Y"
    m_ra = re.search(
        r"read\s+as\s+[\"']?([^\"'.;]{2,90}?)[\"']?\s+instead\s+of\s+[\"']?([^\"'.;]{2,90}?)[\"']?(?:[.;]|$)",
        clean_new,
        re.IGNORECASE,
    )
    if m_ra:
        return m_ra.group(2).strip(), m_ra.group(1).strip(), "read_as"

    # Pattern 4: Compare dates between original and amendment
    old_dates = extract_dates(old_text)
    new_dates = extract_dates(clean_new)
    if old_dates and new_dates and old_dates[0].lower() != new_dates[0].lower():
        return old_dates[0], new_dates[0], "date_pair"

    # Pattern 5: Compare normalized currency / unit quantities
    old_num, old_unit, old_norm = parse_number_and_unit(old_text)
    new_num, new_unit, new_norm = parse_number_and_unit(clean_new)
    if old_norm is not None and new_norm is not None and abs(old_norm - new_norm) > 1e-6:
        ov = f"{old_num:g} {old_unit or ''}".strip()
        nv = f"{new_num:g} {new_unit or ''}".strip()
        return ov, nv, "qty_pair"

    return None, None, "none"


def classify_semantic_category(
    *,
    matched_clause: Optional[TenderClause],
    amendment_text: str,
    old_value: Optional[str],
    new_value: Optional[str],
    pattern: str,
    date_kind: Optional[str],
    fy_changed: bool,
    old_num: Optional[float],
    new_num: Optional[float],
    is_unchanged: bool,
) -> ChangeCategory:
    if is_unchanged:
        return "UNCHANGED"

    low = (amendment_text or "").lower()

    if any(k in low for k in ("deleted", "omitted", "stands cancelled", "stands withdrawn", "removed", "waived")):
        return "DELETED"

    if matched_clause is None or any(
        k in low for k in ("new clause", "newly added", "inserted as", "addition of clause", "new requirement")
    ):
        return "ADDED"

    if any(k in low for k in ("it is clarified", "clarification:", "for avoidance of doubt", "hereby clarified")):
        if old_num is None and new_num is None and not date_kind and not fy_changed:
            return "CLARIFIED"

    # Domain-specific semantic categories take priority over generic MODIFIED
    if date_kind in ("submission_closing", "bid_opening", "pre_bid_meeting") or (
        old_value and new_value and parse_date_obj(old_value) and parse_date_obj(new_value)
    ):
        return "DEADLINE_CHANGE"

    if fy_changed or any(
        k in low for k in ("eligibility", "similar work", "experience", "turnover", "net worth", "qualification", "financial year")
    ):
        if any(k in low for k in ("turnover", "net worth", "financial year")) and not fy_changed:
            if any(k in low for k in ("minimum", "average annual", "eligibility", "qualify")):
                return "ELIGIBILITY_CHANGE"
            return "FINANCIAL_CHANGE"
        return "ELIGIBILITY_CHANGE"

    if any(
        k in low
        for k in ("earnest money", "emd", "bank guarantee", "pbg", "performance security", "tender fee", "inr", "crore", "lakh", "liquidated damages", "bid security", "bid validity", "price")
    ):
        return "FINANCIAL_CHANGE"

    if any(
        k in low
        for k in ("grid-forming", "grid forming", "gfm", "round trip efficiency", "rte", "iec", "iso", "ieee", "cybersecurity", "specification", "inverter", "battery", "technical", "mw", "mwh", "cycle life")
    ):
        return "TECHNICAL_CHANGE"

    if pattern in ("read_as", "in_place_of") or "replaced with" in low or "substituted with" in low:
        return "REPLACED"

    if old_num is not None and new_num is not None and old_num != new_num:
        return "NUMERICAL_CHANGE"

    if "clarified" in low or "clarification" in low:
        return "CLARIFIED"

    return "MODIFIED"


def _build_impact_explanation(
    category: ChangeCategory,
    direction: ChangeDirection,
    parameter: Optional[str],
    old_val: Optional[str],
    new_val: Optional[str],
    fy_old: list[str],
    fy_new: list[str],
    date_kind: Optional[str],
) -> str:
    param = parameter or "Requirement"
    if category == "UNCHANGED":
        return f"No material change detected for {param}; existing reviewed compliance remains valid."
    if category == "DELETED":
        return f"{param} has been deleted/waived. Remove redundant compliance artifacts and confirm bid documents do not reference the cancelled requirement."
    if category == "ADDED":
        return f"New requirement introduced ({param}). Create a corresponding compliance task and gather supporting documentation before submission."
    if category == "DEADLINE_CHANGE":
        if date_kind == "bid_opening":
            return f"Bid opening schedule changed ({old_val or 'original'} → {new_val or 'revised'}). Informational update only — do not confuse with submission closing deadline."
        return f"Submission deadline shifted ({old_val or 'original'} → {new_val or 'revised'}). Update submission calendar, portal scheduling, and downstream validity dates."
    if fy_old and fy_new and fy_old != fy_new:
        dropped = [y for y in fy_old if y not in fy_new]
        added = [y for y in fy_new if y not in fy_old]
        detail = f"window shifted from {', '.join(fy_old)} to {', '.join(fy_new)}"
        if added:
            detail += f" (new year(s) needed: {', '.join(added)}"
            if dropped:
                detail += f"; dropped: {', '.join(dropped)}"
            detail += ")"
        return f"{param} {detail}. Even if the threshold amount is unchanged, recompute averages and obtain audited statements for the new financial year(s)."
    if category == "FINANCIAL_CHANGE":
        if old_val and new_val:
            return f"{param} changed ({old_val} → {new_val}, {direction.lower()}). Re-validate bank guarantees, financial approvals, and bid pricing assumptions."
        return f"Financial obligation updated for {param}. Review banking instruments and commercial schedules."
    if category == "TECHNICAL_CHANGE":
        if direction == "STRICTER":
            return f"{param} became stricter ({direction.lower()}). Confirm vendor/OEM datasheets, test certificates, and BOQ compliance before bidding."
        return f"Technical specification changed for {param}. Verify engineering compliance and supplier commitments."
    if category == "ELIGIBILITY_CHANGE":
        return f"Eligibility criterion revised for {param}. Re-verify supporting certificates, experience proof, and audited statements."
    if category == "CLARIFIED":
        return f"Clarification issued for {param}. Confirm existing bid preparation aligns with the clarified interpretation."
    if old_val and new_val:
        return f"{param} revised from '{old_val}' to '{new_val}' ({direction.lower()}). Reopen linked checklist items and update submission documents."
    return f"{param} modified by corrigendum. Review original clause against amended text and update affected bid deliverables."


def compute_diff_segments(
    old_text: str,
    new_text: str,
    max_tokens: int = 240,
) -> tuple[list[DiffSegment], list[DiffSegment]]:
    """
    Compute clean word-level side-by-side diff segments between original and amended text.
    Always works regardless of whether the summary came from an LLM or heuristic path.
    """
    old_clean = _clean(old_text)
    new_clean = _clean(new_text)

    if not old_clean and not new_clean:
        return [], []
    if not old_clean:
        return [], [DiffSegment(op="insert", text=new_clean)]
    if not new_clean:
        return [DiffSegment(op="delete", text=old_clean)], []

    old_tokens = old_clean.split()[:max_tokens]
    new_tokens = new_clean.split()[:max_tokens]

    matcher = difflib.SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)
    orig_segs: list[DiffSegment] = []
    amd_segs: list[DiffSegment] = []

    def append_seg(target: list[DiffSegment], op: str, chunk: list[str]) -> None:
        if not chunk:
            return
        text = " ".join(chunk)
        if target and target[-1].op == op:
            target[-1].text = f"{target[-1].text} {text}"
        else:
            target.append(DiffSegment(op=op, text=text))  # type: ignore[arg-type]

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            append_seg(orig_segs, "equal", old_tokens[i1:i2])
            append_seg(amd_segs, "equal", new_tokens[j1:j2])
        elif tag == "delete":
            append_seg(orig_segs, "delete", old_tokens[i1:i2])
        elif tag == "insert":
            append_seg(amd_segs, "insert", new_tokens[j1:j2])
        elif tag == "replace":
            append_seg(orig_segs, "delete", old_tokens[i1:i2])
            append_seg(amd_segs, "insert", new_tokens[j1:j2])

    return orig_segs, amd_segs


def analyze_semantic_change(
    matched_clause: Optional[TenderClause],
    amendment: AmendmentItem,
) -> StructuredChangeDetail:
    """Deterministic semantic & quantitative analysis of an amendment against its matched clause."""
    old_text = matched_clause.text if matched_clause else ""
    new_text = amendment.raw_text or ""
    combined_context = f"{matched_clause.title if matched_clause else ''} {old_text} {new_text}"

    date_kind = detect_date_kind(new_text) or detect_date_kind(old_text)
    # The submission date may only anchor a validity period.
    if "bid validity" in new_text.lower() and re.search(r"\d+\s+days", new_text, re.I) and not detect_date_kind(new_text):
        date_kind = None
    parameter = infer_changed_parameter(combined_context, date_kind=date_kind)

    fy_old = extract_financial_years(old_text)
    fy_new = extract_financial_years(new_text)
    fy_changed = bool(fy_old and fy_new and fy_old != fy_new)

    is_unchanged = _is_effectively_unchanged(old_text, new_text, amendment) if matched_clause is not None else False
    if fy_changed:
        is_unchanged = False

    old_val, new_val, pattern = _extract_old_new_pair(old_text, new_text, amendment)

    # Check if the amendment's stated "old" value conflicts with the matched original clause
    old_value_conflict = False
    if matched_clause is not None and pattern in ("from_to", "in_place_of", "read_as") and old_val:
        old_num_stated, _, old_norm_stated = parse_number_and_unit(old_val)
        orig_num_actual, _, orig_norm_actual = parse_number_and_unit(old_text)
        if old_norm_stated is not None and orig_norm_actual is not None:
            # Only flag conflict when same category unit family is present in a short clause
            if abs(old_norm_stated - orig_norm_actual) > 1e-6 and re.sub(r"\s+", " ", old_val.lower()) not in re.sub(r"\s+", " ", old_text.lower()):
                # Check if stated old number actually exists anywhere in original clause
                stated_digits = re.search(r"\d+(?:\.\d+)?", old_val)
                if stated_digits and stated_digits.group(0) not in old_text:
                    old_value_conflict = True

    old_num: Optional[float] = None
    new_num: Optional[float] = None
    old_norm: Optional[float] = None
    new_norm: Optional[float] = None
    unit: Optional[str] = None
    old_date: Optional[str] = None
    new_date: Optional[str] = None

    if old_val or new_val:
        if old_val and parse_date_obj(old_val):
            old_date = old_val
        if new_val and parse_date_obj(new_val):
            new_date = new_val
        if not old_date and not new_date:
            old_num, old_u, old_norm = parse_number_and_unit(old_val or "")
            new_num, new_u, new_norm = parse_number_and_unit(new_val or "")
            unit = new_u or old_u

    # Fallback date/FY extraction if pair pattern didn't capture them
    if not old_date and not new_date and date_kind:
        od = extract_dates(old_text)
        nd = extract_dates(new_text)
        if od:
            old_date = od[0]
        if nd:
            new_date = nd[0]

    category = classify_semantic_category(
        matched_clause=matched_clause,
        amendment_text=new_text,
        old_value=old_val,
        new_value=new_val,
        pattern=pattern,
        date_kind=date_kind,
        fy_changed=fy_changed,
        old_num=old_num,
        new_num=new_num,
        is_unchanged=is_unchanged,
    )

    # Compute change direction
    modality_dir = _detect_modality_shift(old_text, new_text)
    if is_unchanged:
        direction: ChangeDirection = "UNCHANGED"
    elif category == "DELETED":
        direction = "REMOVED"
    elif category == "ADDED":
        direction = "ADDED"
    elif old_date and new_date:
        d_old, d_new = parse_date_obj(old_date), parse_date_obj(new_date)
        if d_old and d_new:
            direction = "EXTENDED" if d_new > d_old else ("SHORTENED" if d_new < d_old else "UNCHANGED")
        else:
            direction = "SHIFTED"
    elif fy_changed and (old_norm is None or new_norm is None or abs(old_norm - new_norm) < 1e-6):
        direction = "SHIFTED"
    elif modality_dir is not None:
        direction = modality_dir
    elif old_norm is not None and new_norm is not None:
        direction = _compare_numeric_direction(old_norm, new_norm, unit)
    elif category == "REPLACED":
        direction = "REPLACED"
    elif category == "CLARIFIED":
        direction = "CLARIFIED"
    else:
        direction = "UNKNOWN"

    # Build summary & action strings
    clean_old = _clean(old_text)
    clean_new = _clean(new_text)
    if is_unchanged:
        delta_summary = f"No material change detected for {parameter or 'this clause'}."
        action_required = "No update required; retain existing compliance status."
    elif fy_changed and (old_norm is None or new_norm is None or abs(old_norm - new_norm) < 1e-6):
        delta_summary = (
            f"Financial year window shifted from [{', '.join(fy_old)}] to [{', '.join(fy_new)}] "
            f"(threshold amount unchanged)."
        )
        action_required = f"Review and gather audited statements for {', '.join(fy_new)}."
    elif old_val and new_val:
        delta_summary = f"Changed from '{old_val}' to '{new_val}'."
        action_required = f"Update {parameter or 'requirement'} from '{old_val}' to '{new_val}'."
    elif category == "DELETED":
        delta_summary = f"Requirement deleted/waived: {clean_new[:180]}"
        action_required = f"Remove/waive compliance requirement linked to {matched_clause.clause_id if matched_clause else 'this amendment'}."
    elif category == "ADDED":
        delta_summary = f"New requirement added: {clean_new[:180]}"
        action_required = f"Add new checklist item and prepare documentation: {clean_new[:140]}"
    elif category == "CLARIFIED":
        delta_summary = f"Clarification issued: {clean_new[:180]}"
        action_required = f"Confirm bid submission aligns with clarification: {clean_new[:140]}"
    elif modality_dir == "STRICTER":
        delta_summary = f"Requirement tightened ({parameter or 'clause'}): changed from optional/preferred to mandatory."
        action_required = f"Update compliance plan and OEM confirmation to satisfy mandatory {parameter or 'requirement'}."
    else:
        delta_summary = f"Amendment states: {clean_new[:180]}"
        action_required = f"Review and align bid documents with amendment: {clean_new[:140]}"

    impact_explanation = _build_impact_explanation(
        category=category,
        direction=direction,
        parameter=parameter,
        old_val=old_val or old_date,
        new_val=new_val or new_date,
        fy_old=fy_old,
        fy_new=fy_new,
        date_kind=date_kind,
    )

    return StructuredChangeDetail(
        change_category=category,
        legacy_change_type=map_category_to_legacy(category),
        changed_parameter=parameter,
        old_requirement=clean_old,
        new_requirement=clean_new,
        old_value=old_val or old_date,
        new_value=new_val or new_date,
        old_numerical_value=old_num,
        new_numerical_value=new_num,
        old_date=old_date,
        new_date=new_date,
        date_kind=date_kind,
        unit=unit,
        financial_years_old=fy_old,
        financial_years_new=fy_new,
        change_direction=direction,
        impact_explanation=impact_explanation,
        delta_summary=delta_summary,
        action_required=action_required,
        is_unchanged=is_unchanged,
        old_value_conflict=old_value_conflict,
    )
