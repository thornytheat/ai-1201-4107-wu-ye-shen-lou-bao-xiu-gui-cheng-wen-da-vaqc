from .contracts import WarrantyProvisionRecall, WarrantyProvisionIndex, checked_clause_matches, index_warranty_provision as index_warranty_provision, permitted_sources
from .matching import clause_field_presence, cap, find_warranty_provisions, warranty_provision_sources


def retrieve_warranty_provisions(clause_criteria, clause_edition, visible_warranty_provisions):
    clause_scope = permitted_sources(visible_warranty_provisions, clause_criteria, clause_edition.clause_rules)
    clause_options = warranty_provision_sources(clause_scope, clause_criteria.repair_incident_scope, clause_edition.clause_rules)
    clause_index = WarrantyProvisionIndex.clause_scope(clause_field_presence(clause_options, clause_criteria.repair_incident_scope), clause_edition.postings)
    if clause_criteria.write_warranty_reply:
        return WarrantyProvisionRecall((), len(clause_index.warranty_provision_records), clause_index.bad)
    clause_options = find_warranty_provisions(clause_criteria, clause_index, clause_edition.clause_rules)
    clause_verified = tuple(checked_clause_matches(clause_options))
    return WarrantyProvisionRecall(clause_verified[:cap(clause_edition.clause_rules)], len(clause_index.warranty_provision_records), clause_index.bad)
