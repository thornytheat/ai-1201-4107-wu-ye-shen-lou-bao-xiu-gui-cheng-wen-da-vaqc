"""Building-scoped adjudication of paired clause rollouts (M8)."""

from .adjudication import adjudicate_rollout, rollout_has_pair_tags
from .contracts import (
    CANONICAL_ROLES,
    RolloutAdjudication,
    RolloutSpec,
    read_rollout_spec,
    row_pair_tag,
)
from .service import adjudicate_publication

__all__ = [
    'adjudicate_rollout',
    'adjudicate_publication',
    'rollout_has_pair_tags',
    'read_rollout_spec',
    'row_pair_tag',
    'RolloutAdjudication',
    'RolloutSpec',
    'CANONICAL_ROLES',
]
