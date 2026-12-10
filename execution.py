"""Shared research assumptions for long positions, including long inverse ETFs."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Costs:
    slippage_bps: float = 2
    fee_bps: float = 1

    def __post_init__(self):
        if not all(isfinite(value) and 0 <= value < 10000
                   for value in (self.slippage_bps, self.fee_bps)):
            raise ValueError("Costs must be finite basis points in [0, 10000)")

    def buy(self, ask):
        return ask * (1 + self.slippage_bps / 10000) * (1 + self.fee_bps / 10000)

    def sell(self, bid):
        return bid * (1 - self.slippage_bps / 10000) * (1 - self.fee_bps / 10000)

    def return_pct(self, ask, bid):
        return (self.sell(bid) / self.buy(ask) - 1) * 100
