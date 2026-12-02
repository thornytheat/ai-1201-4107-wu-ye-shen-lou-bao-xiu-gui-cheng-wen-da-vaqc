import re
import unicodedata

from ..contracts import Rejected
from .contracts import Token

_WORD = re.compile(r"[^\W_]+(?:[\u0300-\u036f]+|[-’'./][^\W_]+)*", re.UNICODE)


def fold(value):
    return unicodedata.normalize('NFKC', value).casefold()


def lex(text):
    return tuple(Token(fold(match.group()), match.start(), match.end())
                 for match in _WORD.finditer(text))


def clause_tokens(text):
    return tuple(clause_token.text for clause_token in lex(text))


def clause_span(tokens, original, selected, replacement):
    left, right = tokens[0].start, tokens[-1].end
    return {'span': [left, right], 'before': original[left:right],
            'after': ' '.join(replacement), 'rule': selected}


def dictionary(clause_rules):
    entries = clause_rules.get('repair_incident_scope_aliases', {})
    if not isinstance(entries, dict) or len(entries) > 1000:
        raise Rejected('invalid-dictionary', 'aliases must be a bounded map')
    clause_cleaned_aliases = {}
    for source, clause_target in entries.items():
        if not isinstance(clause_target, str) or len(source) > 120 or len(clause_target) > 120:
            raise Rejected('invalid-dictionary', 'each alias and expansion must be short text')
        original, replacement = clause_tokens(source), clause_tokens(clause_target)
        if not original or not replacement or (original in clause_cleaned_aliases and clause_cleaned_aliases[original] != replacement):
            raise Rejected('invalid-dictionary', 'normalized alias keys must be nonempty and unambiguous')
        if any(any(ch.isdigit() for ch in word) for word in original) and not set(original) <= set(replacement):
            raise Rejected('protected-model-code', 'numeric identifiers must be preserved by alias expansion')
        clause_cleaned_aliases[original] = replacement
    return clause_cleaned_aliases


def expand(text, clause_dictionary):
    tokens = lex(text)
    clause_terms = tuple(clause_token.text for clause_token in tokens)
    clause_maximum_terms = max(map(len, clause_dictionary), default=0)
    clause_result, clause_changes = [], []
    offset = 0
    while offset < len(tokens):
        for clause_width in range(min(clause_maximum_terms, len(tokens) - offset), 0, -1):
            phrase = clause_terms[offset:offset + clause_width]
            if phrase in clause_dictionary:
                expansion = clause_dictionary[phrase]
                clause_result.extend(expansion)
                clause_changes.append(clause_span(tokens[offset:offset + clause_width], text, 'published-alias', expansion))
                offset += clause_width
                break
        else:
            clause_result.append(clause_terms[offset])
            offset += 1
    return tuple(clause_result), clause_changes


def exact_limits(text, clause_terms, markers):
    tokens = lex(text)
    query_model = {clause_token.text for clause_token in tokens if any(char.isdigit() for char in clause_token.text)}
    if not query_model <= set(clause_terms):
        raise Rejected('model-not-preserved', 'query rewriting lost a model identifier')
    groups = {fold(value) for value in markers}
    if groups and len(query_model & groups) > 1:
        raise Rejected('ambiguous-model', 'choose a single requested model')
    return query_model


def apply(clause_draft, repair_incident_scope, clause_rules):
    follow = {clause_tokens(value) for value in clause_rules.get('followups', []) if isinstance(value, str)}
    clause_draft.followup = clause_tokens(clause_draft.text) in follow
    current_clause, clause_changes = expand(clause_draft.text, dictionary(clause_rules))
    if not clause_draft.followup:
        clause_draft.clause_terms, clause_draft.clause_changes = current_clause, clause_changes
        return
    if not repair_incident_scope.prior_focus:
        clause_draft.write_warranty_reply = 'expired-or-missing-context'
        clause_draft.clause_terms = ()
        return
    clause_draft.clause_terms = clause_tokens(repair_incident_scope.prior_focus)
    clause_draft.clause_changes = [{'rule': 'live-citation-context', 'after': ' '.join(clause_draft.clause_terms)}]
