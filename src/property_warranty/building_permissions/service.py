from collections import Counter

from .contracts import WarrantyProvisionScreening
from .conditions import check_clause_eligibility , can_read as can_read


def visible_warranty_provisions(clause_edition, clause_query):
    return tuple(warranty_provision for warranty_provision in clause_edition.warranty_provision_records if can_read(warranty_provision, clause_edition.authority, clause_query, clause_edition.live_settings)), {}


def review_clause_match(clause_match, clause_query, clause_rules):
    return check_clause_eligibility(clause_match.warranty_provision, clause_query, clause_rules)


def screen_warranty_provisions(clause_matches, clause_query, clause_rules):
    clause_rejections = Counter()
    clause_eligible_pool = []
    for clause_match in clause_matches:
        clause_verdict = review_clause_match(clause_match, clause_query, clause_rules)
        if clause_verdict.usable:
            clause_eligible_pool.append(clause_match.enrich(cite_clearance_quantity=clause_verdict.quantity, checks=clause_verdict.details))
        else:
            clause_rejections[clause_verdict.code] += 1
    return WarrantyProvisionScreening(tuple(clause_eligible_pool), dict(clause_rejections))


def clause_eligibility_summary(clause_result):
    return {'eligible': len(clause_result.clause_eligible), 'excluded': sum(clause_result.clause_rejections.values()),
            'reason_codes': tuple(sorted(clause_result.clause_rejections))}
