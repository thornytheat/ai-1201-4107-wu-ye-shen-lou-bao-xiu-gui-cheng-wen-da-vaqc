from dataclasses import dataclass
from collections import Counter
import math
import re
import unicodedata

from ..contracts import WarrantyProvisionMatch, Rejected

INDEXABLE = ('clause_heading', 'warranty_provision_terms', 'warranty_provision_facets', 'text', 'channel')


def clause_terms(text):
    clause_tokens = unicodedata.normalize('NFKC', text).casefold()
    return tuple(re.findall(r"[^\W_]+(?:[-’'./][^\W_]+)*", clause_tokens))


def index_warranty_provision(raw):
    counter = Counter()
    for field in INDEXABLE:
        value = raw.get(field, '')
        if isinstance(value, str) and len(value) <= 16_000:
            counter.update(clause_terms(value))
        elif isinstance(value, list) and len(value) <= 100:
            for phrase in value:
                if isinstance(phrase, str) and len(phrase) <= 240:
                    counter.update(clause_terms(phrase))
    return counter


@dataclass(frozen=True)
class WarrantyProvisionRecall:
    clause_matches: tuple[WarrantyProvisionMatch, ...]
    indexed: int
    malformed: int


@dataclass(frozen=True)
class WarrantyProvisionIndex:
    warranty_provision_records: dict[str, dict]
    clause_terms: dict[str, dict[str, int]]
    lengths: dict[str, int]
    bad: int

    @classmethod
    def clause_scope(cls, warranty_provision_records, postings):
        valid = {warranty_provision['id']: warranty_provision for warranty_provision in warranty_provision_records if isinstance(warranty_provision.get('clause_heading'), str) and warranty_provision['clause_heading'].strip()}
        masked = {}
        lengths = dict.fromkeys(valid, 0)
        for word, frequency in postings.items():
            clause_visible = {key: count for key, count in frequency.items() if key in valid}
            if clause_visible:
                masked[word] = clause_visible
                for key, count in clause_visible.items():
                    lengths[key] += count
        return cls(valid, masked, lengths, len(warranty_provision_records) - len(valid))


def permitted_sources(warranty_provision_records, clause_criteria, clause_rules):
    clause_requested = clause_criteria.repair_incident_scope.options.get('warranty_provision_sources')
    known = clause_rules.get('warranty_provision_sources')
    if known is not None and (not isinstance(known, list) or any(not isinstance(value, str) for value in known)):
        raise Rejected('invalid-sources', 'published sources must be a list of names')
    if clause_requested is not None and (not isinstance(clause_requested, list) or any(not isinstance(value, str) for value in clause_requested)):
        raise Rejected('invalid-sources', 'sources must be a list of names')
    if clause_requested is not None and known is not None and not set(clause_requested) <= set(known):
        raise Rejected('unregistered-source', 'requested source is outside the catalog')
    if clause_requested is None:
        return warranty_provision_records
    selected = set(clause_requested)
    return tuple(warranty_provision for warranty_provision in warranty_provision_records if warranty_provision.get('warranty_provision_publisher', 'operations') in selected)


def checked_clause_matches(collected):
    seen = set()
    for match in collected:
        if match.key in seen:
            raise Rejected('duplicate-candidate', 'multiple recall results used the same key', 500)
        if not math.isfinite(match.clause_score) or match.clause_score < 0:
            raise Rejected('invalid-candidate-score', 'recall produced an invalid score', 500)
        seen.add(match.key)
        yield match
