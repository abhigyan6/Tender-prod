"""Extract separate instructions from government corrigendum forms."""
import re
from datetime import datetime

from core.matcher import MatchResult
from core.semantic_diff import StructuredChangeDetail

OPENING = re.compile(r"technical\s+bid\s+opening|opening\s+of\s+(?:the\s+)?technical\s+bid", re.I)
DATE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}\b")
TIME = re.compile(r"\b\d{1,2}:\d{2}\s*(?:AM|PM)\b", re.I)
NOTE = re.compile(r"\b(?:note|clarification)\s*[:–-]", re.I)


def form_parts(text):
    if not re.search(r"corrigendum\s+input\s+form", text, re.I):
        return []
    field = re.search(r"\bbid\s+opening\s+date\b(?=[\s|:(]*\d{1,2}/)", text, re.I)
    if not field or not re.search(r"\w*chnical\s+bid\s+opening\s+date\s+extension", text, re.I):
        return []
    body = text[field.start():]
    starts = [0, *(m.start() for m in NOTE.finditer(body)), len(body)]
    return [body[a:b].strip() for a, b in zip(starts, starts[1:]) if body[a:b].strip()]


def form_change(item, clauses):
    text = " ".join(item.raw_text.split())
    if item.form_field == "technical_opening":
        dates = DATE.findall(text)
        if len(dates) != 1:
            return None
        try:
            new = datetime.strptime(dates[0], "%d/%m/%Y")
        except ValueError:
            return None
        time = TIME.search(text)
        value = dates[0] + (" " + time.group() if time else "")
        matches = [c for c in clauses if OPENING.search(c.text)]
        clause = matches[0] if len(matches) == 1 else None
        old = None
        direction = "UNKNOWN"
        if clause:
            source = " ".join(clause.text.split())
            tail = source[OPENING.search(source).end():]
            prior = re.match(r"(?: online)?(?: date)?[\s|:()\-]*(\d{1,2}/\d{1,2}/\d{4})", tail, re.I)
            if prior:
                try:
                    previous = datetime.strptime(prior[1], "%d/%m/%Y")
                    old = prior[1]
                    if new != previous:
                        direction = "EXTENDED" if new > previous else "SHORTENED"
                except ValueError:
                    pass
        summary = f"Technical bid opening is scheduled for {value}."
        if not old:
            summary += " The previous opening date could not be verified."
        if re.search(r"technical presentation", text, re.I):
            summary += " A technical presentation follows."
        if re.search(r"opening of (?:the )?financial bid", text, re.I):
            summary += " The form also specifies financial bid opening afterward."
        detail = StructuredChangeDetail("DEADLINE_CHANGE", "MODIFIED", "Technical bid opening",
            old_value=old, new_value=value, new_date=dates[0], old_date=old, date_kind="bid_opening",
            change_direction=direction, delta_summary=summary, impact_explanation=summary,
            action_required=f"Calendar the technical bid opening for {value} and confirm the sequence of events with the authority.")
    elif item.form_field == "note" and re.search(r"infrastructure projects? shall pertain to", text, re.I):
        candidates = []
        for c in clauses:
            lower = c.text.lower()
            if "infrastructure" in lower and "experience" in lower:
                score = sum(word in lower for word in ("eligibility", "previous", "completed", "supporting documents", "ppp"))
                candidates.append((score, c))
        best = max((score for score, _ in candidates), default=0)
        matches = [c for score, c in candidates if score == best and score > 0]
        clause = matches[0] if len(matches) == 1 else None
        scope = re.split(r"shall pertain to\s+", text, maxsplit=1, flags=re.I)[-1]
        scope = re.sub(r"(?<=\.)\s+[a-z]{1,2}$", "", scope)
        summary = "Qualifying infrastructure experience is clarified to cover " + scope
        detail = StructuredChangeDetail("CLARIFIED", "CLARIFIED", "Eligible infrastructure experience",
            change_direction="CLARIFIED", delta_summary=summary, impact_explanation=summary,
            action_required="Check each cited project against the clarified sectors and referenced infrastructure list. Attach supporting work orders or certificates.")
    else:
        return None
    detail.old_requirement = clause.text if clause else ""
    detail.new_requirement = item.raw_text
    return MatchResult(clause, [], "form_field" if clause else "none",
                       0.85 if clause else 0, len(matches) > 1), detail
