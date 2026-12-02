import math

from ..contracts import Rejected, finite, integer
from .contracts import WarrantyProvisionSelection, WarrantyProvisionMerit


def top(clause_scored):
    return sorted(clause_scored, key=lambda clause_entry: (-clause_entry[0], clause_entry[1].key))


def clause_unique_matches(clause_matches):
    lookup = {}
    for clause_match in clause_matches:
        previous = lookup.get(clause_match.key)
        if previous is None or clause_match.clause_score > previous.clause_score:
            lookup[clause_match.key] = clause_match
    return list(lookup.values())


def quality(clause_match):
    relevant = WarrantyProvisionMerit.of(clause_match)
    return (relevant.relevance / (1 + relevant.relevance), relevant.situation,
            math.log1p(relevant.available) / 7)


def scaled(clause_score, clause_match):
    return clause_match.enrich(cite_priority_score=round(clause_score, 8))


def label(warranty_provision, key, default):
    raw = warranty_provision.get(key, default)
    return raw if isinstance(raw, str) and raw.strip() else default


def validate_clause_score(clause_match):
    if isinstance(clause_match.clause_score, bool) or not isinstance(clause_match.clause_score, (int, float)) or not math.isfinite(clause_match.clause_score) or clause_match.clause_score < 0:
        return 'invalid-relevance'
    strength = clause_match.clause_signals.get('cite_observed_value')
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not math.isfinite(strength):
        return 'unusable-context-value'
    return None


def tie_policy(clause_query, clause_rules):
    preference = clause_query.repair_incident_scope.options.get('tie_priority', 'stable-id')
    if preference not in ('stable-id', 'freshest'):
        raise Rejected('invalid-tie-priority', 'tie_priority must specify stable-id or freshest')
    return preference


def clause_relevance_floor(clause_query, clause_rules):
    if 'minimum_relevance' not in clause_query.repair_incident_scope.options:
        return 0.0
    return finite(clause_query.repair_incident_scope.options['minimum_relevance'], 'minimum_relevance', 0, 1_000_000)


def select_clause_matches(clause_matches, clause_query, clause_rules, clause_routing, limit):
    families = {}
    conflicts, surviving = 0, []
    for item in clause_matches:
        citation = item.clause_signals['citation']
        families.setdefault(citation['warranty_provision_group'], []).append(item)
    for items in families.values():
        clause_preferred = max(int(clause_match.clause_signals['citation']['edition']) for clause_match in items)
        current_clause = [clause_match for clause_match in items if clause_match.clause_signals['citation']['edition'] == clause_preferred]
        grounds = {clause_match.clause_signals['qualification'].strip().casefold() for clause_match in current_clause}
        if len(grounds) != 1:
            conflicts += 1
            continue
        surviving.append(top((clause_match.clause_score, clause_match) for clause_match in current_clause)[0])
    selected = top(surviving)
    if not selected:
        return WarrantyProvisionSelection((), {'conflicting-authority': conflicts} if conflicts else {}, ('no-agreed-evidence',), clause_routing)
    clause_floor = finite(clause_rules.get('minimum_citation_score', 0.6), 'minimum_citation_score', 0.01, 100)
    clause_result, weak, chars = [], 0, 0
    for clause_score, clause_match in selected:
        quote_length = len(clause_match.clause_signals['citation']['quote'])
        if clause_score < clause_floor:
            weak += 1
            continue
        if len(clause_result) < limit and chars + quote_length <= 1400:
            clause_result.append(scaled(clause_score, clause_match))
            chars += quote_length
    holds = {key: count for key, count in [('conflicting-authority', conflicts), ('weak-evidence', weak)] if count}
    return WarrantyProvisionSelection(tuple(clause_result), holds, ('authority-and-coverage',), clause_routing)


def plan_repair_priority(clause_match, clause_query, clause_rules):
    clause_recorded = clause_match.clause_signals.get('estimated_triage_hours')
    if clause_recorded is None:
        return clause_match
    preference = clause_query.repair_incident_scope.options.get('plan_repair_preference')
    if preference is None:
        return clause_match
    wanted = finite(preference, 'plan_repair_preference', 0, 1_000_000)
    direction = 1
    deviation = direction * (clause_recorded - wanted)
    if deviation > 0:
        return clause_match.enrich(clause_outside_preference=True)
    relative = min(1.0, -deviation / max(1, wanted))
    return clause_match.enrich(clause_outside_preference=False,
                      clause_relative_preference=round(relative, 4))



def clause_timing_eligible(clause_record, clause_criteria):
    latest = clause_criteria.repair_incident_scope.options.get('clause_computed_after')
    if latest is None:
        return True
    clause_threshold = integer(latest, 'clause_computed_after', clause_minimum=1)
    if clause_threshold > clause_criteria.repair_incident_scope.clause_as_of:
        raise Rejected('future-ranking-cutoff', 'ranking freshness cutoff cannot be after the request')
    clause_stamp = clause_record.warranty_provision.get('plan_repair_updated_at')
    if not isinstance(clause_stamp, int):
        return False
    clause_observed = integer(clause_stamp, 'plan_repair_updated_at')
    return clause_threshold <= clause_observed <= clause_criteria.repair_incident_scope.clause_as_of


def clause_readiness_threshold(options):
    value = options.get('clause_minimum_clearance')
    if value is None:
        return None
    return finite(value, 'clause_minimum_clearance', 0, 100_000)
