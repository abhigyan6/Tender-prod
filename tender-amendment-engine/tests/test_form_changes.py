from core.clause_parser import parse_amendment_items_from_pages, generate_initial_checklist
from core.impact_engine import analyze_amendments
from core.models import TenderClause


def test_opening_and_scope_are_separate_and_grounded():
    items = parse_amendment_items_from_pages([(1, """Corrigendum Input Form
Technical Bid Opening Date Extension
Bid Opening Date (15/04/2027) (10:30 AM onwards)
Followed by detailed technical presentation and opening of the financial bid
Note: Regarding point 6 of the pre-bid replies, it is clarified that
Infrastructure projects shall pertain to Tourism/Leisure including the master list.""")])
    clauses = [
        TenderClause(clause_id="6.3", page_number=7, text="Date and time for opening of Technical bid online will be notified later"),
        TenderClause(clause_id="8.1", page_number=12, text="Eligibility requires previous experience in infrastructure PPP projects."),
    ]
    for source in (clauses, clauses[1:]):
        checklist = generate_initial_checklist(source)
        date, scope = analyze_amendments(source, items, checklist, use_dense_model=False)
        assert date.original_clause_ref.page_number == (7 if len(source) == 2 else 0)
        assert date.change_direction == "UNKNOWN" and date.needs_human_review
        assert date.new_value == "15/04/2027 10:30 AM"
        assert "financial bid" in date.delta_summary
        assert scope.original_clause_ref.page_number == 12
        assert scope.change_category == "CLARIFIED" and "Tourism/Leisure" in scope.delta_summary
        assert all(i.affected_checklist_items for i in [date, scope])
