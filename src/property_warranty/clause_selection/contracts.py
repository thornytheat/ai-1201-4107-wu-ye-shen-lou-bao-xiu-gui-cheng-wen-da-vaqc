from dataclasses import dataclass, field

from ..contracts import WarrantyProvisionMatch


@dataclass(frozen=True)
class WarrantyProvisionSelection:
    found: tuple[WarrantyProvisionMatch, ...]
    holds: dict[str, int] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    route: dict = field(default_factory=dict)


@dataclass(frozen=True)
class WarrantyProvisionMerit:
    relevance: float
    situation: float
    available: float

    @classmethod
    def of(cls, clause_match):
        return cls(clause_match.clause_score, clause_match.clause_signals['cite_observed_value'], clause_match.clause_signals.get('cite_clearance_quantity') or 0.0)
