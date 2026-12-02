from ..contracts import Rejected, finite, identifier, integer, words
from .contracts import WarrantyProvisionClearance


def row_status(warranty_provision, clause_query):
    if warranty_provision.get('clause_status') != 'open':
        return 'closed-record' if warranty_provision.get('clause_status') in ('closed', 'paused', 'withdrawn') else 'malformed-state'
    clause_begin = integer(warranty_provision.get('warranty_provision_live_from'), 'warranty_provision_live_from')
    end = integer(warranty_provision.get('warranty_provision_live_until'), 'warranty_provision_live_until')
    if clause_begin >= end:
        return 'invalid-effective-window'
    if not clause_begin <= clause_query.repair_incident_scope.clause_as_of < end:
        return 'outside-effective-window'
    if warranty_provision.get('area') != clause_query.clause_area and warranty_provision.get('area') != '*':
        return 'out-of-area'
    if clause_query.required:
        clause_recorded = {value.casefold() for value in words(warranty_provision.get('warranty_provision_facets'), 'warranty_provision_facets')}
        if not clause_query.required <= clause_recorded:
            return 'missing-requested-tag'
    flags = words(warranty_provision.get('warranty_provision_restrictions', []), 'warranty_provision_restrictions')
    if 'suspended' in flags:
        return 'suspended-record'
    if 'administrative-hold' in flags:
        return 'administrative-hold'
    return None


def check_clause_eligibility(warranty_provision, clause_query, clause_rules):
    try:
        failure = row_status(warranty_provision, clause_query)
        if failure:
            return WarrantyProvisionClearance(failure)
        holds = review_holds(warranty_provision, clause_query, clause_rules)
        if holds:
            return WarrantyProvisionClearance('operator-hold', details=holds)
        protection = clearance_record(warranty_provision, clause_query, clause_rules)
        if protection:
            return WarrantyProvisionClearance(protection)
        clause_constraints = inspect_clause_requirements(warranty_provision, clause_query.clause_constraints)
        if clause_constraints:
            return WarrantyProvisionClearance('outside-clause-measurements', details=clause_constraints)
        return clause_conditions(warranty_provision, clause_query, clause_rules)
    except Rejected as error:
        return WarrantyProvisionClearance('malformed-' + error.code.removeprefix('invalid-'))


def request_flag(options, name):
    value = options.get(name, False)
    if type(value) is not bool:
        raise Rejected('invalid-boolean', f'{name} must be boolean')
    return value


def served_capacity(warranty_provision, total_label, deduction_labels):
    stock = integer(warranty_provision.get(total_label), total_label, maximum=100_000)
    deductions = tuple(integer(warranty_provision.get(label, 0), label, maximum=100_000) for label in deduction_labels)
    if sum(deductions) > stock:
        return None
    return stock - sum(deductions)


def review_holds(warranty_provision, clause_query, clause_rules):
    holds = warranty_provision.get('warranty_provision_holds', [])
    if not isinstance(holds, list) or len(holds) > 64:
        raise Rejected('invalid-review-holds', 'review_holds must list time-bounded holds')
    clause_active = []
    for clause_entry in holds:
        if not isinstance(clause_entry, dict):
            raise Rejected('invalid-review-hold', 'review hold must be an object')
        start = integer(clause_entry.get('from'), 'review hold start')
        until = integer(clause_entry.get('until'), 'review hold end')
        if start >= until:
            raise Rejected('invalid-review-hold', 'invalid review hold interval')
        code = identifier(clause_entry.get('code'), 'review hold code')
        scope = clause_entry.get('audience', 'all')
        if scope not in ('all', 'public', 'operators'):
            raise Rejected('invalid-review-hold', 'unrecognized review hold audience')
        operator = clause_query.repair_incident_scope.actor.administrator
        applicable = scope == 'all' or (scope == 'operators' and operator) or (scope == 'public' and not operator)
        if applicable and start <= clause_query.repair_incident_scope.clause_as_of < until:
            clause_active.append(code)
    return tuple(sorted(set(clause_active)))


def clearance_record(warranty_provision, clause_query, clause_rules):
    wanted = clause_rules.get('clearance_version')
    if wanted is None:
        return None
    required = integer(wanted, 'clearance_version', clause_minimum=1, maximum=10_000)
    clause_stamp = warranty_provision.get('warranty_provision_approval')
    if not isinstance(clause_stamp, dict) or clause_stamp.get('schema') != required:
        return 'clearance-version-unavailable'
    write_warranty_reply = integer(clause_stamp.get('issued'), 'clearance issue time')
    expiry = integer(clause_stamp.get('expires'), 'clearance expiry time')
    if not write_warranty_reply <= clause_query.repair_incident_scope.clause_as_of < expiry:
        return 'clearance-expired'
    issuers = words(clause_rules.get('clearance_issuers', []), 'clearance_issuers')
    if issuers and clause_stamp.get('issuer') not in issuers:
        return 'clearance-issuer-unrecognized'
    return None


def has_grant(warranty_provision, actor):
    try:
        roles = set(words(warranty_provision.get('grants', []), 'grants'))
        subjects = set(words(warranty_provision.get('readers', []), 'readers'))
        clause_blocked = set(words(warranty_provision.get('deny_readers', []), 'deny_readers'))
    except Rejected:
        return False
    return actor.subject not in clause_blocked and (actor.subject in subjects or bool(set(actor.roles) & roles))


def can_read(warranty_provision, authority, clause_query, clause_rules):
    current_clause = authority.get(warranty_provision['id'])
    if current_clause is None or warranty_provision.get('_revision') != current_clause.get('_revision'):
        return False
    if not has_grant(current_clause, clause_query.repair_incident_scope.actor):
        return False
    return check_clause_eligibility(current_clause, clause_query, clause_rules).usable


def clause_conditions(warranty_provision, clause_query, clause_rules):
    if not has_grant(warranty_provision, clause_query.repair_incident_scope.actor):
        return WarrantyProvisionClearance('denied')
    if warranty_provision.get('approved') is not True:
        return WarrantyProvisionClearance('unapproved-document')
    edition = integer(warranty_provision.get('edition'), 'edition', clause_minimum=1)
    low = integer(clause_rules.get('lowest_edition', 1), 'lowest_edition', clause_minimum=1)
    if edition < low:
        return WarrantyProvisionClearance('document-edition-expired')
    text = warranty_provision.get('text')
    if not isinstance(text, str) or not text.strip():
        return WarrantyProvisionClearance('document-body-unavailable')
    return WarrantyProvisionClearance(details=('visible-live-edition',))


REPAIR_MEASURES = {'clause_notice_days': (90.0, 'max'), 'repair_grade': (7.0, 'min'), 'attachment_limit': (20.0, 'min'), 'estimated_review_hours': (180.0, 'max')}


def inspect_clause_requirements(clause_option, clause_requirements):
    failed = []
    for field, bound in clause_requirements.items():
        clause_width, direction = REPAIR_MEASURES[field]
        measured = finite(clause_option.get(field), field, 0, clause_width)
        if direction == 'min' and measured < bound:
            failed.append(field)
        if direction == 'max' and measured > bound:
            failed.append(field)
    return tuple(failed)
