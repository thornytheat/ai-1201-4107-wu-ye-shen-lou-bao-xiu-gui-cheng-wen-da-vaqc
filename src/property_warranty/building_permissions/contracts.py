from dataclasses import dataclass

from ..contracts import WarrantyProvisionMatch


@dataclass(frozen=True)
class WarrantyProvisionScreening:
    clause_eligible: tuple[WarrantyProvisionMatch, ...]
    clause_rejections: dict[str, int]


@dataclass(frozen=True)
class WarrantyProvisionClearance:
    code: str | None = None
    quantity: float | None = None
    details: tuple[str, ...] = ()

    @property
    def usable(self):
        return self.code is None
