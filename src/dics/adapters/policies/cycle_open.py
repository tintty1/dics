"""SpacingCycleOpenPolicy - opens cycles when price moves X% from last POC."""

from decimal import Decimal

from dics.config import Config
from dics.domain import Cycle
from dics.ports import CycleOpenPolicy


class SpacingCycleOpenPolicy(CycleOpenPolicy):
    """Opens a new cycle when new POC is X% away from all existing open cycle POCs.

    Ensures new cycles are spaced apart from ALL open cycles, preventing
    multiple cycles from being opened at the same price level.
    """

    def __init__(self, config: Config):
        self.config = config

    def should_open(
        self,
        pair: str,
        current_price: Decimal,
        last_cycle: Cycle | None,
        open_cycles: list[Cycle] | None = None,
        new_poc: Decimal | None = None,
    ) -> bool:
        """Check if a new cycle should be opened based on POC spacing.

        Spacing is measured POC-to-POC, not by current price.
        """
        pair_config = self.config.get_pair(pair)
        spacing_pct = pair_config.min_cycle_spacing_pct / Decimal("100")

        # Use new_poc if provided, otherwise fall back to current_price
        reference_price = new_poc if new_poc is not None else current_price

        # Check against all open cycles' POCs
        if open_cycles:
            for cycle in open_cycles:
                price_diff = abs(reference_price - cycle.poc)
                distance_pct = price_diff / cycle.poc
                if distance_pct < spacing_pct:
                    return False

        # If no open cycles, check against last cycle's POC (may be closed)
        elif last_cycle is not None:
            price_diff = abs(reference_price - last_cycle.poc)
            distance_pct = price_diff / last_cycle.poc
            if distance_pct < spacing_pct:
                return False

        return True
