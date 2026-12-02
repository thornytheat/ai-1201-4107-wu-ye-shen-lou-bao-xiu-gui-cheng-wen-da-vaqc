from dataclasses import replace
from pathlib import Path

from .contracts import RepairIncidentScope, decode, integer
from .warranty_register.service import WarrantyProvisionRegister
from .repair_dialogue.service import parse_clause_query, review_cite_dictionary
from .clause_postings.service import index_warranty_provision, retrieve_warranty_provisions
from .building_permissions.service import screen_warranty_provisions, visible_warranty_provisions , can_read
from .warranty_evidence.service import context_for_warranty_provisions 
from .clause_selection.service import order_clause_matches
from .warranty_reply.service import write_warranty_reply

TITLE = '物业渗漏保修规程问答'
PACKAGE = 'property_warranty'
CLAUSE_LOOKUP = '/api/warranty/answer'
CLAUSE_EXPOSURE_ENABLED = False


class WarrantyProvisionDesk:
    def __init__(self, path):
        self.clause_registry = WarrantyProvisionRegister(path, index_warranty_provision, retire_warranty_provision_withdrawals=True, validate=check_clause_publication)

    def health(self):
        clause_edition_id = self.clause_registry.current_clause()
        return {'service': PACKAGE, 'status': 'ready' if clause_edition_id else 'waiting-for-catalog',
                'release': clause_edition_id,
                'building_releases': self.clause_registry.building_rollout_status()['building_releases']}

    def building_status(self):
        return self.clause_registry.building_rollout_status()

    def seed(self, path):
        bundle = decode(Path(path).read_text(encoding='utf-8'))
        return self.clause_registry.publish(bundle['initial'])

    def search(self, clause_request_body, actor):
        repair_incident_scope = RepairIncidentScope.from_body(clause_request_body, actor)

        def evaluate_clause(clause_edition, traffic, prior_clause_receipt):
            clause_query = parse_clause_query(repair_incident_scope, clause_edition.clause_rules)
            if clause_query.followup:
                clause_context = timely_focus(prior_clause_receipt, clause_edition, clause_query)
                if clause_context:
                    clause_query = parse_clause_query(replace(repair_incident_scope, prior_focus=clause_context), clause_edition.clause_rules)
            clause_visible, clause_exclusions = visible_warranty_provisions(clause_edition, clause_query)
            pool = retrieve_warranty_provisions(clause_query, clause_edition, clause_visible)
            clause_eligible_pool = screen_warranty_provisions(pool.clause_matches, clause_query, clause_edition.clause_rules)
            if clause_exclusions:
                clause_eligible_pool = replace(clause_eligible_pool, clause_rejections=clause_eligible_pool.clause_rejections | clause_exclusions)
            contextual = context_for_warranty_provisions(clause_eligible_pool.clause_eligible, clause_query, clause_edition, traffic)
            selected = order_clause_matches(contextual, clause_query, clause_edition.clause_rules)
            return write_warranty_reply(clause_edition, clause_query, pool, clause_eligible_pool, contextual, selected)

        return self.clause_registry.decide(repair_incident_scope, clause_request_body, evaluate_clause)


def check_clause_publication(clause_rules):
    review_cite_dictionary(clause_rules)


def timely_focus(turn, clause_edition, clause_query):
    if not turn or not turn.get('citations') or not turn.get('focus'):
        return ''
    ttl = integer(clause_edition.clause_rules.get('followup_ttl', 900), 'followup_ttl', 1, 86400)
    if not 0 <= clause_query.repair_incident_scope.clause_as_of - turn['at'] <= ttl:
        return ''
    open_clause_transaction = {warranty_provision['id']: warranty_provision for warranty_provision in clause_edition.warranty_provision_records}
    for citation in turn['citations']:
        warranty_provision = open_clause_transaction.get(citation['id'])
        if warranty_provision is None or warranty_provision['_revision'] != citation['row_version'] or not can_read(warranty_provision, clause_edition.authority, clause_query, clause_edition.live_settings):
            return ''
        clause_begin, end = citation['span']
        if warranty_provision['text'][clause_begin:end] != citation['quote']:
            return ''
    return turn['focus']
