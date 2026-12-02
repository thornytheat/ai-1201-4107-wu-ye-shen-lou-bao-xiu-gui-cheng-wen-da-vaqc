"""M8 building rollout service facade.

The register owns the SQLite chain and calls :func:`adjudicate_rollout` inside
the publication transaction.  This module is the stable, dependency-free entry
point for callers (and tests) that want to parse a publication body and obtain
the per-building adjudication without touching the ledger directly.
"""

from typing import Any

from .adjudication import adjudicate_rollout, rollout_has_pair_tags
from .contracts import (
    RolloutAdjudication,
    RolloutSpec,
    read_rollout_spec,
    row_pair_tag,
)

__all__ = [
    'adjudicate_publication',
    'adjudicate_rollout',
    'rollout_has_pair_tags',
    'read_rollout_spec',
    'row_pair_tag',
    'RolloutAdjudication',
    'RolloutSpec',
]


def adjudicate_publication(publication: dict[str, Any], *,
                           coverage: list[str] | tuple[str, ...] | None = None,
                           pointers: dict[str, int] | None = None,
                           base_release: int = 0,
                           new_release: int = 1,
                           operation_id: str = 'rollout') -> RolloutAdjudication:
    """Parse a publication body and adjudicate its paired building rollout.

    ``publication`` is the raw amendment object accepted by the publish entry
    (with ``upsert`` and an optional ``rollout``/``pairs`` declaration).
    """
    upserts = tuple(publication.get('upsert', []) or [])
    spec = read_rollout_spec(publication)
    if spec is None and not rollout_has_pair_tags(upserts):
        raise ValueError('publication does not declare a building rollout or pair tags')
    return adjudicate_rollout(
        upserts=upserts, rollout=spec, coverage=coverage or publication.get('settings', {}).get('building_coverage', []),
        pointers=dict(pointers or {}), base_release=base_release, new_release=new_release,
        operation_id=str(publication.get('operation_id') or operation_id),
        batch_id=spec.batch_id if spec is not None else None)
