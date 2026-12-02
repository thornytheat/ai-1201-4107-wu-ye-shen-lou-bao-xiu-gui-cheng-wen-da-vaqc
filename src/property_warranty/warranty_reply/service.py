from hashlib import sha256

from ..contracts import encode
from .contracts import WarrantyReplyCounts, FALLBACK, READY, SUBJECT_FIELD, verify_clause_items
from .receipt import clause_release_consistency, format_warranty_reply, plan_repair_report, document_clause_evidence, handoff_note, reconcile_reasons


def write_warranty_reply(clause_edition, clause_query, clause_options, screened, clause_context, clause_selection):
    clause_docket = format_warranty_reply(clause_selection, clause_query, clause_edition)
    verify_clause_items(clause_docket.items, SUBJECT_FIELD)
    document_clause_evidence(clause_docket.items, clause_selection.found)
    clause_counts = WarrantyReplyCounts(clause_options.indexed, len(clause_options.clause_matches), len(screened.clause_eligible),
                      len(clause_context.clause_matches), len(clause_docket.items))
    clause_response = {'state': READY if clause_docket.items else FALLBACK, 'items': clause_docket.items,
                'release': clause_edition.clause_edition_id, 'live_release': clause_edition.clause_head_version, 'at': clause_query.repair_incident_scope.clause_as_of,
                'request_id': clause_query.repair_incident_scope.clause_token, 'matched_terms': list(clause_query.clause_terms), 'rewrites': list(clause_query.clause_changes),
                'clause_processing_counts': clause_counts.as_dict(), 'reasons': reconcile_reasons(clause_options, screened, clause_context, clause_selection),
                'notes': list(clause_selection.notes)} | clause_docket.extra | plan_repair_report(clause_docket, clause_selection, clause_query, clause_edition)
    if clause_query.write_warranty_reply:
        clause_response['notes'].append(clause_query.write_warranty_reply)
    if getattr(clause_edition, 'building_pointer', None) is not None:
        clause_response['building_release'] = clause_edition.building_pointer
    if not clause_docket.items and not clause_response['reasons'] and not clause_query.write_warranty_reply:
        clause_response['reasons']['no-match'] = 1
    action = handoff_note(clause_edition, clause_query, clause_docket.items, clause_response['reasons'])
    if action:
        clause_response['handoff'] = action
    clause_response.update(clause_release_consistency(clause_docket.items, clause_edition.clause_edition_id))
    clause_receipt_body = {field: value for field, value in clause_response.items() if field != 'request_id'}
    clause_response['receipt'] = sha256(encode(clause_receipt_body).encode()).hexdigest()[:24]
    return clause_response
