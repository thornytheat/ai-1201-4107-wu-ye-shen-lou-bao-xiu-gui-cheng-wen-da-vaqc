
from ..contracts import Rejected, finite, identifier, integer
from .contracts import WarrantyProvisionHold


def setting_int(clause_rules, key, default, maximum=4_102_444_800):
    return integer(clause_rules.get(key, default), key, maximum=maximum)


def with_clause_facts(clause_match, value, marker, **values):
    return clause_match.enrich(cite_observed_value=value, cite_observation_mode=marker, **values)


def time_value(warranty_provision, key):
    return integer(warranty_provision.get(key), key)


def verify_clause_provenance(clause_match, clause_edition, clause_query):
    origin = clause_match.warranty_provision.get('cite_published_signal')
    if origin is None and clause_edition.clause_rules.get('require_provenance') is not True:
        return None, None
    if not isinstance(origin, dict):
        return None, 'signal-provenance-missing'
    source = identifier(origin.get('publisher'), 'signal publisher')
    channels = clause_edition.clause_rules.get('cite_signal_publishers', [])
    if not isinstance(channels, list) or any(not isinstance(value, str) for value in channels):
        raise Rejected('invalid-signal-sources', 'allowed signal publishers must be a list')
    if channels and source not in channels:
        return None, 'signal-publisher-untrusted'
    time = integer(origin.get('recorded_at'), 'signal recorded time')
    if time > clause_query.repair_incident_scope.clause_as_of:
        return None, 'signal-provenance-from-future'
    clause_version = integer(origin.get('batch'), 'signal batch', clause_minimum=1)
    return {'publisher': source, 'observed_at': time, 'batch': clause_version, 'release': clause_edition.clause_edition_id}, None


def extract_clause_quote(warranty_provision, span):
    clause_request_body = warranty_provision['text']
    if not isinstance(span, list) or len(span) != 2 or any(type(i) is not int for i in span):
        return None
    clause_begin, end = span
    if not 0 <= clause_begin < end <= len(clause_request_body):
        return None
    clause_quotation = clause_request_body[clause_begin:end]
    if not clause_quotation.strip() or len(clause_quotation) > 720:
        return None
    return clause_quotation


def cite_feature(clause_match, clause_query, clause_edition, clause_routing):
    clause = clause_match.warranty_provision
    now = clause_query.repair_incident_scope.clause_as_of
    signed = time_value(clause, 'recorded_at')
    if signed > now:
        return WarrantyProvisionHold('future-approval')
    span = clause_match.clause_signals.get('span')
    clause_quotation = extract_clause_quote(clause, span)
    if clause_quotation is None:
        return WarrantyProvisionHold('excerpt-unavailable')
    edition = integer(clause.get('edition'), 'edition', clause_minimum=1)
    source = identifier(clause.get('publication'), 'publication')
    issuers = clause_edition.clause_rules.get('approved_publications', [])
    if issuers and source not in issuers:
        return WarrantyProvisionHold('issuer-unapproved')
    citation_class = clause.get('publication_kind', 'operative')
    if citation_class not in ('operative', 'amending'):
        return WarrantyProvisionHold('non-operative-excerpt')
    clause_minimum = setting_int(clause_edition.clause_rules, 'minimum_excerpt_terms', 2, 60)
    if len(set(clause_quotation.casefold().split())) < clause_minimum:
        return WarrantyProvisionHold('insufficient-excerpt-content')
    claim = clause.get('answer_key')
    if not isinstance(claim, str) or not claim.strip() or len(claim) > 100:
        return WarrantyProvisionHold('missing-clause-qualification')
    if claim.casefold() not in clause_quotation.casefold():
        return WarrantyProvisionHold('qualification-not-grounded')
    family = identifier(clause.get('clause_family'), 'clause_family')
    clause_evidence = {'id': clause_match.key, 'edition': edition, 'row_version': clause['_revision'],
                'source': source, 'span': span, 'quote': clause_quotation, 'warranty_provision_group': family}
    return with_clause_facts(clause_match, float(edition), 'grounded', citation=clause_evidence, qualification=claim)


def calculate_response(warranty_provision, clause_requested):
    first = finite(warranty_provision.get('clause_notice_days'), 'clause_notice_days', 0, 90.0)
    second = finite(warranty_provision.get('repair_grade'), 'repair_grade', 0, 7.0)
    third = finite(warranty_provision.get('attachment_limit'), 'attachment_limit', 0, 20.0)
    fourth = finite(warranty_provision.get('estimated_review_hours'), 'estimated_review_hours', 0, 180.0)
    if min(first, second, third, fourth) < 0:
        raise Rejected('negative-operational-reading', 'operational readings must be nonnegative')
    clause_observed = fourth + 1.5 * second
    return round(min(first * 24, clause_observed), 4)


def bind_cite_observation(clause_match, clause_criteria, clause_edition):
    capture_field = 'plan_repair_updated_at'
    batch_field = 'plan_repair_batch'
    now = clause_criteria.repair_incident_scope.clause_as_of
    warranty_provision_records = clause_match.warranty_provision.get('segments') or [clause_match.warranty_provision]
    values = []
    provenance = set()
    for clause_record in warranty_provision_records:
        if capture_field not in clause_record:
            continue
        clause_recorded = integer(clause_record[capture_field], capture_field)
        if clause_recorded > now:
            continue
        batch = identifier(clause_record.get(batch_field), batch_field)
        values.append(calculate_response(clause_record, clause_criteria.clause_constraints))
        provenance.add((clause_record['_revision'], batch, clause_recorded))
    if not values:
        return clause_match.enrich(estimated_triage_hours=None, warranty_provision_evidence=[])
    metric = values[0]
    certified = [{'release': clause_number, 'batch': lot, 'as_of': clause_clock} for clause_number, lot, clause_clock in sorted(provenance)]
    return clause_match.enrich(estimated_triage_hours=round(metric, 3), warranty_provision_evidence=certified,
                      cite_measure_unit='hours', cite_rules_release=clause_edition.clause_edition_id)



def clause_observation_window(clause_match, clause_edition, repair_incident_scope):
    age_label = 'plan_repair_max_age_seconds'
    maximum = clause_edition.clause_rules.get(age_label)
    if maximum is None:
        return True
    allowed_age = integer(maximum, age_label, 0, 604800)
    stamp_field = 'plan_repair_updated_at'
    batches = clause_match.warranty_provision.get('segments') or [clause_match.warranty_provision]
    for clause_entry in batches:
        value = clause_entry.get(stamp_field)
        if type(value) is not int or not 0 <= repair_incident_scope.clause_as_of - value <= allowed_age:
            return False
    return True
