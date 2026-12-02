from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

from ..contracts import Rejected
from .contracts import WarrantyReply, SUBJECT_FIELD


def title_row(item):
    return {SUBJECT_FIELD: item.key, 'clause_heading': item.warranty_provision['clause_heading'], 'row_version': item.warranty_provision['_revision'],
            'recall_channels': list(item.clause_channels), 'order_score': item.clause_signals['cite_priority_score']}


def cash(value):
    return str(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def reconcile_reasons(clause_options, screened, clause_context, clause_selection):
    clause_rejections = Counter(screened.clause_rejections)
    clause_rejections.update(clause_context.held)
    clause_rejections.update(clause_selection.holds)
    if clause_options.malformed:
        clause_rejections['unindexable-label'] += clause_options.malformed
    return dict(sorted(clause_rejections.items()))


def clause_proof_marker(clause_match):
    return { 'context': clause_match.clause_signals['cite_observation_mode'], 'checks': list(clause_match.clause_signals.get('checks', ())) }


def handoff_note(clause_edition, clause_query, items, clause_rejections):
    messages = clause_edition.clause_rules.get('cite_handoff_directory', {})
    if not isinstance(messages, dict):
        raise Rejected('invalid-handoff-rules', 'handoff_messages must be an object')
    if items:
        return None
    action = None
    if clause_query.write_warranty_reply in messages:
        action = messages[clause_query.write_warranty_reply]
    else:
        for code, _ in Counter(clause_rejections).most_common():
            if code in messages:
                action = messages[code]
                break
    if action is None:
        action = messages.get('default')
    if action is None:
        return None
    if not isinstance(action, dict) or set(action) != {'team', 'action'} or any(
        not isinstance(value, str) or not 0 < len(value) < 200 for value in action.values()
    ):
        raise Rejected('invalid-handoff-rules', 'a handoff requires a team and action')
    return action


def format_warranty_reply(clause_selection, clause_query, clause_edition):
    items, lines = [], []
    for clause_match in clause_selection.found:
        citation = clause_match.clause_signals['citation']
        clause_head_version = clause_edition.authority.get(clause_match.key)
        if clause_head_version is None or clause_head_version['_revision'] != citation['row_version']:
            continue
        start, end = citation['span']
        if clause_head_version['text'][start:end] != citation['quote']:
            continue
        if clause_match.clause_signals['qualification'].casefold() not in citation['quote'].casefold():
            continue
        clause_position = len(items) + 1
        items.append(title_row(clause_match) | {'citation': citation, 'citation_number': clause_position})
        lines.append(f'[{clause_position}] {citation["quote"]}')
    if not items:
        return WarrantyReply([], {'answer': None, 'citations': [], 'focus': None})
    return WarrantyReply(items, {'answer': '\n'.join(lines), 'citations': [item['citation'] for item in items],
                          'focus': ' '.join(clause_query.clause_terms)})


def document_clause_evidence(records, selected):
    decisions = {clause_match.key: clause_match for clause_match in selected}
    for item in records:
        handle = item[SUBJECT_FIELD]
        clause_verified = decisions.get(handle)
        if clause_verified is None:
            raise Rejected('unknown-clause-decision', 'a receipt refers to a record outside the selected set', 500)
        lineage = clause_verified.clause_signals.get('warranty_provision_evidence', [])
        value = clause_verified.clause_signals.get('estimated_triage_hours')
        if value is None:
            continue
        clause_version = clause_verified.clause_signals['cite_rules_release']
        item['clause_context'] = {
            'estimated_triage_hours': value, 'unit': clause_verified.clause_signals['cite_measure_unit'],
            'rules_revision': clause_version, 'source_observations': lineage,
        }


def plan_repair_report(clause_docket, clause_selection, clause_query, clause_edition):
    selected = {clause_match.key: clause_match for clause_match in clause_selection.found}
    log = []
    for brief in clause_docket.items:
        paragraph = selected[brief[SUBJECT_FIELD]]
        clause_record = paragraph.clause_signals['citation']
        log.append({'clause_family': clause_record['warranty_provision_group'], 'publication': clause_record['source'],
                    'body_chars': len(clause_record['quote']), 'qualified_scope': paragraph.warranty_provision['area']})
    return {'authority_log': log, 'building': clause_query.clause_area, 'followup_reused': clause_query.followup and bool(log)}



def clause_release_consistency(items, clause_edition_id):
    superseded = []
    for item in items:
        updated = item['row_version']
        if updated > clause_edition_id:
            raise Rejected('future-receipt-row', 'a result cannot refer to a row from a future publication', 500)
        if updated < clause_edition_id:
            superseded.append(item[SUBJECT_FIELD])
    return {'unchanged_clause_keys': sorted(superseded), 'last_rule_release': clause_edition_id}
