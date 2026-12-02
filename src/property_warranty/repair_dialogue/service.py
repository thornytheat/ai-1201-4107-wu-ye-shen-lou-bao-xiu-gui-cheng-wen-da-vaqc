from ..contracts import Rejected
from .contracts import RepairIncidentScopeQuery, allow_required_terms, read_repair_incident_scope, review_areas, start
from .formulation import apply, dictionary


def review_cite_dictionary(clause_rules):
    dictionary(clause_rules)
    review_areas(clause_rules)
    allow_required_terms(frozenset(), clause_rules)


def parse_clause_query(repair_incident_scope, clause_rules):
    clause_draft, required = start(repair_incident_scope, clause_rules)
    apply(clause_draft, repair_incident_scope, clause_rules)
    allowed = review_areas(clause_rules)
    allow_required_terms(required, clause_rules)
    if clause_draft.clause_area and allowed and clause_draft.clause_area not in allowed:
        raise Rejected('unknown-area', f'{clause_draft.clause_area} is outside published coverage')
    if not clause_draft.clause_terms and not clause_draft.write_warranty_reply:
        raise Rejected('empty-terms', 'query contains no searchable terms')
    unique_terms = tuple(dict.fromkeys(clause_draft.clause_terms))
    if len(unique_terms) > 48:
        raise Rejected('too-many-terms', 'at most 48 distinct search terms are allowed')
    return RepairIncidentScopeQuery(repair_incident_scope, unique_terms, clause_draft.clause_area, clause_draft.clause_minimum, required,
                       tuple(clause_draft.clause_changes), clause_draft.endpoints, clause_draft.followup, clause_draft.write_warranty_reply, read_repair_incident_scope(repair_incident_scope.options))
