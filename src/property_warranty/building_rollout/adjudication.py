"""Pure building-by-building adjudication of a paired clause batch."""

from collections import defaultdict
from dataclasses import replace
from typing import Any

from ..contracts import Rejected
from .contracts import (
    CANONICAL_ROLES,
    PAIR_APPROVED,
    PAIR_FAILED,
    STATE_ENABLED,
    STATE_HELD,
    STATE_PINNED,
    VERDICT_MISSING,
    VERDICT_READY,
    VERDICT_UNAPPROVED,
    BuildingDecision,
    PairDecision,
    PairMemberVerdict,
    RolloutAdjudication,
    RolloutSpec,
    normalize_building,
    normalize_role,
    row_pair_tag,
)


def rollout_has_pair_tags(upserts: tuple[dict, ...] | list[dict]) -> bool:
    """Whether any batch row self-declares a pair membership."""
    return any(row_pair_tag(row)[0] for row in upserts if isinstance(row, dict))


def _row_index(upserts: tuple[dict, ...]) -> tuple[dict[str, dict], dict[str, dict]]:
    exact: dict[str, dict] = {}
    folded: dict[str, dict] = {}
    for row in upserts:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            continue
        exact[row['id']] = row
        folded.setdefault(row['id'].strip().casefold(), row)
    return exact, folded


def _resolve_row(row_id: str | None, exact: dict[str, dict], folded: dict[str, dict]) -> dict | None:
    if row_id is None:
        return None
    if row_id in exact:
        return exact[row_id]
    return folded.get(row_id.strip().casefold())


def _tagged_groups(upserts: tuple[dict, ...]) -> dict[str, dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for row in upserts:
        if not isinstance(row, dict):
            continue
        pair_raw, role_raw = row_pair_tag(row)
        if pair_raw is None:
            continue
        pair_key = pair_raw.strip().casefold()
        group = groups.setdefault(pair_key, {'pair_id': pair_key, 'building': None,
                                             'roles': {}, 'rows': []})
        building = normalize_building(row.get('area', row.get('building')))
        if building is not None:
            if group['building'] is not None and group['building'] != building:
                raise Rejected('conflicting-pair-building',
                               f'pair {pair_key} declares rows in multiple buildings')
            group['building'] = building
        role = normalize_role(role_raw) if role_raw else None
        group['rows'].append((role, row))
        if role is not None and isinstance(row.get('id'), str):
            if role in group['roles'] and group['roles'][role] != row['id']:
                raise Rejected('duplicate-pair-role',
                               f'pair {pair_key} has two {role} clauses in one batch')
            group['roles'][role] = row['id']
    return groups


def _merged_specs(rollout: RolloutSpec | None,
                  upserts: tuple[dict, ...]) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    declared_ids: set[str] = set()
    if rollout is not None:
        for spec in rollout.pairs:
            bindings = dict(spec.bindings)
            specs.append({'pair_id': spec.pair_id, 'building': spec.building,
                          'required_roles': tuple(spec.required_roles),
                          'bindings': bindings, 'declared': spec.declared})
            if spec.pair_id:
                declared_ids.add(spec.pair_id.casefold())
    for pair_key, group in _tagged_groups(upserts).items():
        if pair_key in declared_ids:
            for spec in specs:
                if spec['pair_id'] and spec['pair_id'].casefold() == pair_key:
                    if spec['building'] is None:
                        spec['building'] = group['building']
                    for role, row_id in group['roles'].items():
                        spec['bindings'].setdefault(role, row_id)
                    break
            continue
        specs.append({'pair_id': pair_key, 'building': group['building'],
                      'required_roles': CANONICAL_ROLES,
                      'bindings': dict(group['roles']), 'declared': False})
    return specs


def _evaluate_pair(spec: dict[str, Any], index: int,
                  exact: dict[str, dict], folded: dict[str, dict]) -> PairDecision:
    pair_id = spec['pair_id'] or f'pair-{index}'
    building = spec['building']
    members: list[PairMemberVerdict] = []
    reasons: list[str] = []
    for role in spec['required_roles']:
        row_id = spec['bindings'].get(role)
        row = _resolve_row(row_id, exact, folded)
        if row is None:
            reason = f'pair-role-missing:{role}' + (f':{row_id}' if row_id else '')
            members.append(PairMemberVerdict(role, row_id, None, VERDICT_MISSING, reason))
            reasons.append(reason)
            continue
        if row.get('approved') is not True:
            approved = row.get('approved')
            reason = f'pair-member-unapproved:{role}:{row["id"]}'
            members.append(PairMemberVerdict(role, row['id'], approved,
                                             VERDICT_UNAPPROVED, reason))
            reasons.append(reason)
            if building is None:
                building = normalize_building(row.get('area', row.get('building')))
            continue
        members.append(PairMemberVerdict(role, row['id'], True, VERDICT_READY, None))
        if building is None:
            building = normalize_building(row.get('area', row.get('building')))
    if building is None:
        raise Rejected('invalid-rollout', f'pair {pair_id} must resolve to a building')
    state = PAIR_APPROVED if not reasons else PAIR_FAILED
    return PairDecision(pair_id=pair_id, building=building, state=state,
                        members=tuple(members), reasons=tuple(sorted(set(reasons))))


def adjudicate_rollout(*, upserts: tuple[dict, ...] | list[dict],
                       rollout: RolloutSpec | None,
                       coverage: list[str] | tuple[str, ...] | None,
                       pointers: dict[str, int],
                       base_release: int,
                       new_release: int,
                       operation_id: str,
                       batch_id: str | None = None) -> RolloutAdjudication:
    """Decide which buildings may run ``new_release``.

    A building advances only when every pair addressed to it has all required
    roles present in the batch and approved.  Failing buildings keep their
    current pointer (or the pre-batch release).  Covered buildings that did not
    participate are pinned to their current pointer / the base release so old
    question phrasing keeps reaching the old clauses.
    """
    upsert_tuple = tuple(upserts)
    exact, folded = _row_index(upsert_tuple)
    specs = _merged_specs(rollout, upsert_tuple)
    if not specs:
        raise Rejected('empty-rollout', 'a rollout batch must declare at least one clause pair')

    pair_decisions = [_evaluate_pair(spec, index, exact, folded)
                      for index, spec in enumerate(specs, 1)]

    by_building: dict[str, list[PairDecision]] = defaultdict(list)
    for decision in pair_decisions:
        by_building[decision.building].append(decision)

    decisions: list[BuildingDecision] = []
    for building in sorted(by_building):
        pairs = tuple(by_building[building])
        passed = all(pair.state == PAIR_APPROVED for pair in pairs)
        previous = pointers.get(building)
        if passed:
            state = STATE_ENABLED
            target = new_release
            reasons: tuple[str, ...] = ()
        else:
            state = STATE_HELD
            target = previous if previous is not None else base_release
            reasons = tuple(sorted({reason for pair in pairs for reason in pair.reasons}))
        decisions.append(BuildingDecision(building, state, target, previous, pairs, reasons))

    covered: list[str] = []
    for value in coverage or ():
        building = normalize_building(value)
        if building and building not in covered:
            covered.append(building)
    for building in covered:
        if building in by_building:
            continue
        previous = pointers.get(building)
        decisions.append(BuildingDecision(
            building, STATE_PINNED,
            previous if previous is not None else base_release,
            previous, (), ()))

    decisions.sort(key=lambda decision: decision.building)
    spec_batch = rollout.batch_id if rollout is not None else None
    return RolloutAdjudication(
        operation_id=operation_id,
        batch_id=batch_id or spec_batch,
        base_release=base_release,
        new_release=new_release,
        decisions=tuple(decisions),
    )
