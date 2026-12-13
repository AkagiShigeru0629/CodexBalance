from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(slots=True)
class ProviderBalance:
    provider: str
    label: str
    ok: bool
    total: Decimal | None
    currency: str = "CNY"
    detail: str = ""
    error: str = ""
    cached: bool = False
    age_seconds: float = 0.0


@dataclass(slots=True)
class BalanceSnapshot:
    active: str | None
    raw_provider: str | None
    providers: tuple[ProviderBalance, ...] = field(default_factory=tuple)
    cached: bool = False
    age_seconds: float = 0.0
    fetched_at: float = 0.0
