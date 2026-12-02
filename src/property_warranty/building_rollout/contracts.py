"""Building-scoped rollout adjudication for paired clause versions.

A publication batch may carry one or more clause *pairs* (the 受理 / intake
clause and the 免责 / disclaimer clause) together with new terminology.  The
release ledger records the batch as one immutable revision; this module decides,
building by building, whether the paired swap is fully approved and therefore
whether that building may be enabled on the new revision.

The adjudication is intentionally decision-only: an unapproved pair never raises
for the whole batch.  The eligible buildings advance their enabled-release
pointer; held buildings stay pinned to their previous enabled revision so the
question-answer path keeps serving the previous caliber.
"""

from dataclasses import dataclass, field
from typing import Any

from ..contracts import Rejected

ROLE_INTAKE = 'intake'
ROLE_DISCLAIMER = 'disclaimer'
CANONICAL_ROLES = (ROLE_INTAKE, ROLE_DISCLAIMER)

# Wire aliases for the two paired roles.  The catalog rows use English codes
# with Chinese headings, so both vocabularies are accepted.
ROLE_ALIASES: dict[str, str] = {
    'intake': ROLE_INTAKE,
    'intake-clause': ROLE_INTAKE,
    'intake-materials': ROLE_INTAKE,
    'acceptance': ROLE_INTAKE,
    'accept': ROLE_INTAKE,
    'report-intake': ROLE_INTAKE,
    'repair-intake': ROLE_INTAKE,
    'repair-report': ROLE_INTAKE,
    '受理': ROLE_INTAKE,
    '受理条款': ROLE_INTAKE,
    '受理环节': ROLE_INTAKE,
    '报修受理': ROLE_INTAKE,
    '报修受理条款': ROLE_INTAKE,
    '登记受理': ROLE_INTAKE,
    'disclaimer': ROLE_DISCLAIMER,
    'disclaimer-clause': ROLE_DISCLAIMER,
    'liability-disclaimer': ROLE_DISCLAIMER,
    'exemption': ROLE_DISCLAIMER,
    'exempt': ROLE_DISCLAIMER,
    'waiver': ROLE_DISCLAIMER,
    '免责': ROLE_DISCLAIMER,
    '免责条款': ROLE_DISCLAIMER,
    '免责声明': ROLE_DISCLAIMER,
    '免责约定': ROLE_DISCLAIMER,
    '豁免': ROLE_DISCLAIMER,
    '责任免除': ROLE_DISCLAIMER,
}

PAIR_ID_KEYS = ('clause_pair', 'clause_pair_id', 'pair_id', 'pair', 'pair_key')
PAIR_ROLE_KEYS = ('clause_pair_role', 'pair_role', 'clause_role', 'pair_role_code', 'role')
BUILDING_KEYS = ('building', 'area', 'building_code', 'building_name')
ROW_ID_KEYS = ('id', 'clause_id', 'warranty_provision_id')

ROLLOUT_TOP_KEYS = ('rollout', 'building_rollout', 'rollout_plan', 'pair_rollout', 'building_rollouts')
PAIRS_TOP_KEYS = ('pairs', 'clause_pairs', 'pair_set', 'building_pairs', 'rollouts')

STATE_ENABLED = 'enabled'
STATE_HELD = 'held'
STATE_PINNED = 'pinned'
PAIR_APPROVED = 'approved'
PAIR_FAILED = 'failed'

VERDICT_READY = 'ready'
VERDICT_MISSING = 'missing'
VERDICT_UNAPPROVED = 'unapproved'


def normalize_code(value: Any, label: str, *, maximum: int = 96) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Rejected('invalid-rollout', f'{label} must be a nonempty code')
    code = value.strip().casefold()
    if len(code) > maximum:
        raise Rejected('invalid-rollout', f'{label} must be at most {maximum} characters')
    return code


def normalize_building(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().casefold()


def normalize_role(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Rejected('invalid-rollout', 'pair role must be a nonempty string')
    key = value.strip().casefold()
    role = ROLE_ALIASES.get(key)
    if role is None:
        raise Rejected('invalid-pair-role',
                       f'unrecognized pair role {value!r}; expected intake or disclaimer')
    return role


def first_present(mapping: dict, keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def row_pair_tag(row: dict) -> tuple[str | None, str | None]:
    """Return (normalized pair id, raw role text) carried by a clause row."""
    pair_value = first_present(row, PAIR_ID_KEYS)
    pair_id = pair_value.strip() if isinstance(pair_value, str) and pair_value.strip() else None
    role_value = first_present(row, PAIR_ROLE_KEYS)
    role = role_value.strip() if isinstance(role_value, str) and role_value.strip() else None
    return pair_id, role


def _role_binding(raw: Any) -> tuple[str, str]:
    if isinstance(raw, dict):
        role_text = first_present(raw, PAIR_ROLE_KEYS + ('role',))
        row_id = first_present(raw, ROW_ID_KEYS + ('row_id',))
    else:
        raise Rejected('invalid-rollout', 'each pair member must be an object')
    if row_id is None or not isinstance(row_id, str) or not row_id.strip():
        raise Rejected('invalid-rollout', 'pair member requires a clause id')
    return normalize_role(role_text), row_id.strip()


@dataclass(frozen=True)
class PairSpec:
    pair_id: str | None
    building: str | None
    required_roles: tuple[str, ...]
    bindings: dict[str, str]
    declared: bool = True


@dataclass(frozen=True)
class RolloutSpec:
    batch_id: str | None
    pairs: tuple[PairSpec, ...]


def _normalize_pair(raw: Any, index: int) -> PairSpec:
    if not isinstance(raw, dict):
        raise Rejected('invalid-rollout', f'pair #{index} must be an object')
    pair_value = first_present(raw, ('pair_id', 'id', 'key', 'pair'))
    pair_id = normalize_code(pair_value, 'pair_id') if pair_value is not None else None
    building = normalize_building(first_present(raw, BUILDING_KEYS))
    required_raw = raw.get('required_roles', CANONICAL_ROLES)
    if not isinstance(required_raw, (list, tuple)) or not required_raw:
        raise Rejected('invalid-rollout', 'required_roles must be a nonempty list')
    required = tuple(dict.fromkeys(normalize_role(role) for role in required_raw))
    bindings: dict[str, str] = {}
    roles_map = raw.get('roles')
    if roles_map is not None:
        if not isinstance(roles_map, dict):
            raise Rejected('invalid-rollout', 'pair roles must map role to clause id')
        for role_text, row_id in roles_map.items():
            role = normalize_role(role_text)
            if not isinstance(row_id, str) or not row_id.strip():
                raise Rejected('invalid-rollout', f'role {role} requires a clause id')
            bindings[role] = row_id.strip()
    members = raw.get('members', raw.get('clauses', raw.get('pair_members')))
    if members is not None:
        if not isinstance(members, list):
            raise Rejected('invalid-rollout', 'pair members must be a list')
        for member in members:
            role, row_id = _role_binding(member)
            bindings[role] = row_id
    return PairSpec(pair_id, building, required, bindings, True)


def read_rollout_spec(publication: dict) -> RolloutSpec | None:
    """Extract the canonical rollout manifest from a publication body.

    Returns ``None`` when the batch does not declare a rollout.  Several
    historical/alternative key spellings are accepted so the publication
    entry stays forgiving.
    """
    source: Any = None
    for key in ROLLOUT_TOP_KEYS:
        if key in publication:
            source = publication[key]
            break
    if source is None:
        for key in PAIRS_TOP_KEYS:
            if key in publication:
                source = {'pairs': publication[key]}
                break
    if source is None and isinstance(publication.get('buildings'), list):
        source = {'buildings': publication['buildings']}
    if source is None:
        return None
    if not isinstance(source, dict):
        raise Rejected('invalid-rollout', 'rollout declaration must be an object')
    raw_pairs = source.get('pairs', source.get('pair_set', source.get('clause_pairs')))
    grouped = source.get('buildings', source.get('building_rollouts'))
    if raw_pairs is None and isinstance(grouped, list):
        raw_pairs = []
        for entry in grouped:
            if not isinstance(entry, dict):
                raise Rejected('invalid-rollout', 'building rollout entry must be an object')
            building = first_present(entry, BUILDING_KEYS)
            entry_pairs = entry.get('pairs', entry.get('pair_set', entry.get('clause_pairs')))
            if not isinstance(entry_pairs, list):
                # A building entry may itself declare the two role clauses.
                entry_pairs = [entry] if first_present(entry, ('roles', 'members', 'pair_id', 'id')) else []
            for raw_pair in entry_pairs:
                if isinstance(raw_pair, dict) and not first_present(raw_pair, BUILDING_KEYS) and building:
                    raw_pair = dict(raw_pair, building=building)
                raw_pairs.append(raw_pair)
    if raw_pairs is None and all(isinstance(value, dict) for value in source.values()):
        # Allow a map of pair_id -> pair declaration.
        raw_pairs = [dict(value, pair_id=key) for key, value in source.items()
                     if key not in ('batch_id', 'id', 'key', 'buildings')]
    if not isinstance(raw_pairs, list) or not raw_pairs:
        raise Rejected('invalid-rollout', 'rollout requires a nonempty pairs list')
    if len(raw_pairs) > 200:
        raise Rejected('invalid-rollout', 'a rollout may contain at most 200 pairs')
    pairs = tuple(_normalize_pair(raw, index) for index, raw in enumerate(raw_pairs, 1))
    batch_value = source.get('batch_id', source.get('id', source.get('key')))
    batch_id = normalize_code(batch_value, 'batch_id') if batch_value is not None else None
    return RolloutSpec(batch_id, pairs)


@dataclass(frozen=True)
class PairMemberVerdict:
    role: str
    row_id: str | None
    approved: Any
    state: str
    reason: str | None

    def as_dict(self) -> dict[str, Any]:
        return {'role': self.role, 'clause': self.row_id, 'approved': self.approved,
                'state': self.state, 'reason': self.reason}


@dataclass(frozen=True)
class PairDecision:
    pair_id: str
    building: str
    state: str
    members: tuple[PairMemberVerdict, ...]
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {'pair_id': self.pair_id, 'building': self.building, 'state': self.state,
                'approved': self.state == PAIR_APPROVED,
                'members': [member.as_dict() for member in self.members],
                'reasons': list(self.reasons)}


@dataclass(frozen=True)
class BuildingDecision:
    building: str
    state: str
    release: int
    previous_release: int | None
    pairs: tuple[PairDecision, ...]
    reasons: tuple[str, ...]

    @property
    def enabled(self) -> bool:
        return self.state == STATE_ENABLED

    def as_dict(self) -> dict[str, Any]:
        return {'building': self.building, 'state': self.state, 'enabled': self.enabled,
                'release': self.release, 'previous_release': self.previous_release,
                'reasons': list(self.reasons),
                'pairs': [pair.as_dict() for pair in self.pairs]}


@dataclass(frozen=True)
class RolloutAdjudication:
    operation_id: str
    batch_id: str | None
    base_release: int
    new_release: int
    decisions: tuple[BuildingDecision, ...]

    @property
    def enabled_buildings(self) -> tuple[str, ...]:
        return tuple(d.building for d in self.decisions if d.state == STATE_ENABLED)

    @property
    def held_buildings(self) -> tuple[str, ...]:
        return tuple(d.building for d in self.decisions if d.state == STATE_HELD)

    @property
    def pinned_buildings(self) -> tuple[str, ...]:
        return tuple(d.building for d in self.decisions if d.state == STATE_PINNED)

    @property
    def building_releases(self) -> dict[str, int]:
        return {d.building: d.release for d in self.decisions}

    @property
    def overall_state(self) -> str:
        enabled = self.enabled_buildings
        held = self.held_buildings
        if enabled and held:
            return 'partial'
        if enabled:
            return 'applied'
        if held:
            return 'all-held'
        return 'pinned-only'

    def as_dict(self) -> dict[str, Any]:
        return {
            'batch_id': self.batch_id,
            'operation_id': self.operation_id,
            'base_release': self.base_release,
            'release': self.new_release,
            'state': self.overall_state,
            'enabled_buildings': list(self.enabled_buildings),
            'held_buildings': list(self.held_buildings),
            'pinned_buildings': list(self.pinned_buildings),
            'building_releases': dict(sorted(self.building_releases.items())),
            'decisions': [decision.as_dict() for decision in self.decisions],
        }
