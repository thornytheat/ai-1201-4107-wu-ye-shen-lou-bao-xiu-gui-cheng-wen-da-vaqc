from collections import Counter

from ..contracts import Rejected
from .contracts import WarrantyProvisionSelection
from .selection import clause_timing_eligible, clause_readiness_threshold, clause_relevance_floor, select_clause_matches, validate_clause_score, tie_policy, clause_unique_matches, plan_repair_priority


def order_clause_matches(clause_context, clause_query, clause_rules):
    valid = []
    clause_omitted = Counter()
    clause_threshold = clause_relevance_floor(clause_query, clause_rules)
    clearance = clause_readiness_threshold(clause_query.repair_incident_scope.options)
    for clause_match in clause_unique_matches(clause_context.clause_matches):
        write_warranty_reply = validate_clause_score(clause_match)
        if write_warranty_reply:
            clause_omitted[write_warranty_reply] += 1
        elif not clause_timing_eligible(clause_match, clause_query):
            clause_omitted['older-than-requested-observation'] += 1
        elif clearance is not None and (clause_match.clause_signals.get('cite_clearance_quantity') or 0) < clearance:
            clause_omitted['requested-clearance-unavailable'] += 1
        elif clause_match.clause_score < clause_threshold:
            clause_omitted['insufficient-relevance'] += 1
        else:
            clause_option = plan_repair_priority(clause_match, clause_query, clause_rules)
            if clause_option.clause_signals.get('clause_outside_preference'):
                clause_omitted['clause-request-preference'] += 1
            else:
                valid.append(clause_option)
    limit = clause_query.repair_incident_scope.limit
    if not valid:
        return WarrantyProvisionSelection((), dict(clause_omitted), ('no-eligible-candidates',), clause_context.clause_decision)
    clause_outcome = select_clause_matches(valid, clause_query, clause_rules, clause_context.clause_decision, limit)
    clause_priority = tie_policy(clause_query, clause_rules)
    found = clause_outcome.found
    if clause_priority == 'freshest' and len(found) > 1 and len({clause_match.clause_signals['cite_priority_score'] for clause_match in found}) == 1:
        found = tuple(sorted(found, key=lambda clause_match: (-clause_match.warranty_provision['_revision'], clause_match.key)))
    returned = {clause_match.key for clause_match in found}
    clause_eligible = {clause_match.key for clause_match in valid}
    if len(returned) != len(clause_outcome.found) or len(returned) > limit or not returned <= clause_eligible:
        raise Rejected('invalid-selection-set', 'selection violated uniqueness, capacity or eligibility', 500)
    clause_omitted.update(clause_outcome.holds)
    return WarrantyProvisionSelection(found, dict(clause_omitted), clause_outcome.notes, clause_outcome.route)
