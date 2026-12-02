from dataclasses import dataclass, field

from ..contracts import RepairIncidentScope, Rejected, finite, words

AREA = 'building'


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class RepairIncidentScopeQuery:
    repair_incident_scope: RepairIncidentScope
    clause_terms: tuple[str, ...]
    clause_area: str
    clause_minimum: float
    required: frozenset[str]
    clause_changes: tuple[dict, ...] = ()
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_warranty_reply: str | None = None
    clause_constraints: dict[str, float] = field(default_factory=dict)


@dataclass
class RepairIncidentScopeDraft:
    text: str
    clause_area: str
    clause_minimum: float
    clause_terms: tuple[str, ...] = ()
    clause_changes: list[dict] = field(default_factory=list)
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_warranty_reply: str | None = None


def start(repair_incident_scope, rules):
    clause_chosen = repair_incident_scope.options.get(AREA, rules.get('building_default', ''))
    if not isinstance(clause_chosen, str) or len(clause_chosen.strip()) > 64:
        raise Rejected('invalid-area', f'{AREA} must be a short string')
    clause_minimum = finite(repair_incident_scope.options.get('minimum', 0), 'minimum', maximum=100_000)
    required = words(repair_incident_scope.options.get('repair_incident_scope_requires', []), 'repair_incident_scope_requires')
    return RepairIncidentScopeDraft(repair_incident_scope.text, clause_chosen.strip().casefold(), clause_minimum), frozenset(tag.casefold() for tag in required)


def review_areas(clause_rules):
    areas = clause_rules.get('building_coverage', [])
    if not isinstance(areas, list) or len(areas) > 100:
        raise Rejected('invalid-areas', 'areas must be a bounded list')
    normal = [value.strip().casefold() for value in words(areas, 'building_coverage')]
    if len(set(normal)) != len(normal) or any(len(value) > 64 for value in normal):
        raise Rejected('invalid-areas', 'area names must be distinct after normalization')
    if areas != normal:
        raise Rejected('invalid-areas', 'published areas must use their canonical lowercase names')
    default = clause_rules.get('building_default', '')
    if normal and default not in normal:
        raise Rejected('invalid-default-area', 'default_area must belong to published coverage')
    return normal


def allow_required_terms(required, clause_rules):
    if 'repair_incident_scope_allowed_facets' not in clause_rules:
        return
    allowed = {tag.casefold() for tag in words(clause_rules['repair_incident_scope_allowed_facets'], 'repair_incident_scope_allowed_facets')}
    if not required <= allowed:
        raise Rejected('invalid-required-tag', 'one or more constraints are outside this catalog')


REPAIR_INCIDENT_SCOPE = {'clause_notice_days': (90.0, 'max'), 'repair_grade': (7.0, 'min'), 'attachment_limit': (20.0, 'min'), 'estimated_review_hours': (180.0, 'max')}


def read_repair_incident_scope(options):
    clause_payload = options.get('repair_incident_scope', {})
    if not isinstance(clause_payload, dict):
        raise Rejected('invalid-clause-requirements', 'supply requirements as named measurements')
    unknown = clause_payload.keys() - REPAIR_INCIDENT_SCOPE.keys()
    if unknown:
        raise Rejected('unsupported-clause-measurement', 'unrecognized measures: ' + ', '.join(sorted(unknown)))
    return {name: finite(value, name, maximum=REPAIR_INCIDENT_SCOPE[name][0])
            for name, value in clause_payload.items()}
