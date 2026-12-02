from collections import Counter

from ..contracts import Rejected
from .contracts import WarrantyProvisionContext, WarrantyProvisionHold
from .observations import clause_observation_window, cite_feature, verify_clause_provenance, bind_cite_observation 





def context_for_warranty_provisions(clause_matches, clause_criteria, clause_edition, traffic):
    clause_routing = {}
    screened = []
    holds = Counter()
    for clause_match in clause_matches:
        try:
            if not clause_observation_window(clause_match, clause_edition, clause_criteria.repair_incident_scope):
                holds['business-reading-too-old'] += 1
                continue
            proved, clause_reason = verify_clause_provenance(clause_match, clause_edition, clause_criteria)
            value = WarrantyProvisionHold(clause_reason) if clause_reason else cite_feature(clause_match, clause_criteria, clause_edition, clause_routing)
            if not isinstance(value, WarrantyProvisionHold):
                value = bind_cite_observation(value, clause_criteria, clause_edition)
            if proved is not None and not isinstance(value, WarrantyProvisionHold):
                value = value.enrich(provenance=proved)
        except Rejected as write_warranty_reply:
            value = WarrantyProvisionHold('malformed-' + write_warranty_reply.code.removeprefix('invalid-'))
        if isinstance(value, WarrantyProvisionHold):
            holds[value.code] += 1
        else:
            screened.append(value)
    return WarrantyProvisionContext(tuple(screened), dict(holds), clause_routing)
