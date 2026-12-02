from dataclasses import dataclass, field

from ..contracts import WarrantyProvisionMatch


@dataclass(frozen=True)
class WarrantyProvisionContext:
    clause_matches: tuple[WarrantyProvisionMatch, ...]
    held: dict[str, int]
    clause_decision: dict = field(default_factory=dict)


@dataclass(frozen=True)
class WarrantyProvisionReading:
    value: float
    observed_at: int
    clause_version: int
    marker: str


@dataclass(frozen=True)
class WarrantyProvisionHold:
    code: str
