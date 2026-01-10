"""TargetCloseLosingSidePolicy - closes losing side at target price."""

from decimal import Decimal

from dics.config import Config
from dics.domain import Position, PositionSide
from dics.ports import CloseLosingSidePolicy


class TargetCloseLosingSidePolicy(CloseLosingSidePolicy):
    """Closes losing side when price returns to target.

    Target is based on close_target_pct:
    - 0 = breakeven (return to avg_price)
    - positive = profit (e.g., 1 = 1% profit)
    - negative = accept loss (e.g., -1 = accept 1% loss)
    """

    def __init__(self, config: Config):
        self.config = config

    def should_close(
        self,
        position: Position,
        current_price: Decimal,
    ) -> bool:
        """Check if losing position should be closed."""
        target_price = self.get_target_price(position)

        if position.side == PositionSide.BUY:
            # Buy-side lost (price went down), waiting for price to recover
            # Close when price rises back to target
            return current_price >= target_price

        else:  # SELL side
            # Sell-side lost (price went up), waiting for price to drop
            # Close when price falls back to target
            return current_price <= target_price

    def get_target_price(self, position: Position) -> Decimal:
        """Calculate target price for closing based on avg_price and target_pct."""
        pair_config = self.config.get_pair(position.pair)
        target_pct = pair_config.close_target_pct / Decimal("100")

        avg_price = position.avg_price

        if position.side == PositionSide.BUY:
            # Buy-side wants price to go UP to close
            # If target_pct=0, close at avg_price (breakeven)
            # If target_pct>0, need price higher (profit)
            # If target_pct<0, accept price lower (loss)
            return avg_price * (1 + target_pct)

        else:  # SELL side
            # Sell-side wants price to go DOWN to close
            # If target_pct=0, close at avg_price (breakeven)
            # If target_pct>0, need price lower (profit)
            # If target_pct<0, accept price higher (loss)
            return avg_price * (1 - target_pct)
