
from ..contracts import WarrantyProvisionMatch, Rejected, finite, words
from .contracts import clause_terms


def cap(rules):
    value = rules.get('recall_limit', 100)
    if type(value) is not int or not 1 <= value <= 300:
        raise Rejected('invalid-recall-limit', 'recall_limit must be between 1 and 300')
    return value


def ordered(values):
    return sorted(values, key=lambda clause_option: (-clause_option.clause_score, clause_option.key))


def minimum_coverage(size, rules):
    ratio = finite(rules.get('minimum_coverage', 0.45), 'minimum_coverage', 0.01, 1.0)
    return max(1, int(size * ratio + 0.99999999))


def clause_phrase_exclusions(clause_query, candidate_words):
    raw = clause_query.repair_incident_scope.options.get('exclude_terms', [])
    clause_blocked = {word for phrase in words(raw, 'exclude_terms') for word in clause_terms(phrase)}
    return bool(clause_blocked & set(candidate_words))


def find_warranty_provisions(clause_query, clause_index, clause_rules):
    wanted = set(clause_query.clause_terms)
    clause_floor = minimum_coverage(len(wanted), clause_rules)
    collection = []
    for key, clause_record in clause_index.warranty_provision_records.items():
        if clause_phrase_exclusions(clause_query, clause_terms(clause_record['clause_heading'])):
            continue
        clause_request_body = clause_record.get('text')
        if not isinstance(clause_request_body, str) or not clause_request_body.strip() or len(clause_request_body) > 16_000:
            continue
        language = clause_query.repair_incident_scope.options.get('language')
        if language is not None and clause_record.get('language', 'en') != language:
            continue
        chunks = []
        offset = 0
        for part in clause_request_body.splitlines(keepends=True):
            trimmed = part.strip()
            clause_begin = offset + len(part) - len(part.lstrip())
            offset += len(part)
            passage = clause_terms(trimmed)
            overlap = wanted & set(passage)
            title = wanted & set(clause_terms(clause_record['clause_heading']))
            if not overlap or len(overlap | title) < clause_floor:
                continue
            density = len(overlap) / (len(passage) + 3)
            chunks.append((len(overlap) + 0.25 * len(title) + density, clause_begin, clause_begin + len(trimmed)))
        if chunks:
            clause_score, clause_begin, finish = min(chunks, key=lambda values: (-values[0], values[1]))
            collection.append(WarrantyProvisionMatch(clause_record, clause_score, ('passage',), {'span': [clause_begin, finish]}))
    return ordered(collection)


def warranty_provision_sources(warranty_provision_records, request, rules):
    choices = request.options.get('warranty_scheme_filter', [])
    if not isinstance(choices, list) or any(not isinstance(value, str) for value in choices):
        raise Rejected('invalid-clause-origin', 'origin selection must be a list of codes')
    stations = rules.get('plan_repair_stations', [])
    permitted = rules.get('plan_repair_sources', [])
    if not isinstance(stations, list) or not isinstance(permitted, list):
        raise Rejected('invalid-clause-provenance', 'publication must register its sources')
    if choices and not set(choices) <= set(stations):
        raise Rejected('unregistered-clause-origin', 'the selected origin is outside current coverage')
    if not choices and not permitted:
        return warranty_provision_records
    return tuple(item for item in warranty_provision_records
                 if (not choices or item.get('warranty_scheme') in choices)
                 and (not permitted or item.get('property_squad') in permitted))



def clause_field_presence(records, input):
    clause_requested = input.options.get('clause_required_fields', [])
    if not isinstance(clause_requested, list) or len(clause_requested) > 8 or any(not isinstance(key, str) for key in clause_requested):
        raise Rejected('invalid-required-fields', 'required_fields needs up to eight names')
    required = frozenset(clause_requested)
    if not required:
        return records
    supported = frozenset(('clause_notice_days', 'repair_grade', 'attachment_limit', 'estimated_review_hours'))
    if not required <= supported:
        raise Rejected('invalid-required-fields', 'only known operational fields can be required')
    return tuple(warranty_provision for warranty_provision in records if all(warranty_provision.get(key) is not None for key in required))
