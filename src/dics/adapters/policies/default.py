"""Default policy implementations"""

from datetime import timedelta
from decimal import Decimal

from dics.domain.entities import Cycle, Position
from dics.domain.value_objects import PositionSide, PriceUpdate
from dics.ports.policies import AveragingPolicy, CloseLosingSidePolicy, CycleOpenPolicy


class SpacingCycleOpenPolicy(CycleOpenPolicy):
    """Open new cycle when price moves X% from last cycle POC"""

    def __init__(self, spacing_pct: Decimal) -> None:
        self._spacing_pct = spacing_pct

    def should_open(
        self,
        pair: str,
        current_price: Decimal,
        last_cycle: Cycle | None,
    ) -> bool:
        # First cycle - always open
        if last_cycle is None:
            return True

        # Calculate price change from last cycle POC
        last_poc = last_cycle.poc
        price_change_pct = abs((current_price - last_poc) / last_poc) * 100

        return price_change_pct >= self._spacing_pct


class NoAveragingPolicy(AveragingPolicy):
    """Never average in - simplest policy"""

    def should_average_in(
        self,
        position: Position,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> bool:
        return False

    def get_quantity(
        self,
        position: Position,
        current_price: Decimal,
    ) -> Decimal:
        # Never called since should_average_in always returns False
        return Decimal("0")


class FixedQuantityAveragingPolicy(AveragingPolicy):
    """Average in with same quantity as original position"""

    def __init__(self, trigger_pct: Decimal = Decimal("2.0")) -> None:
        """
        Args:
            trigger_pct: Price move from avg_price to trigger averaging (e.g., 2%)
        """
        self._trigger_pct = trigger_pct

    def should_average_in(
        self,
        position: Position,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> bool:
        avg_price = position.avg_price
        move_pct = abs((current_price - avg_price) / avg_price) * 100

        if position.side == PositionSide.BUY:
            # Buy side: average in when price drops further
            return current_price < avg_price and move_pct >= self._trigger_pct
        else:
            # Sell side: average in when price rises further
            return current_price > avg_price and move_pct >= self._trigger_pct

    def get_quantity(
        self,
        position: Position,
        current_price: Decimal,
    ) -> Decimal:
        # Use same quantity as original position
        return position.quantity


class TargetCloseLosingSidePolicy(CloseLosingSidePolicy):
    """
    Close losing side when price returns to target.

    Target can be:
    - 0% = breakeven (return to avg_price)
    - 1% = close at 1% profit
    - -1% = close at 1% loss (accept small loss to free up capital)

    Optional auto-close after N days to prevent cycles from being stuck forever.
    """

    def __init__(
        self,
        target_pct: Decimal,
        tolerance_pct: Decimal = Decimal("0.1"),
        auto_close_days: int | None = None,
    ) -> None:
        """
        Args:
            target_pct: Target price move % from avg_price to close
            tolerance_pct: Price tolerance for matching target
            auto_close_days: Auto-close position after N days (None = disabled)
        """
        self._target_pct = target_pct
        self._tolerance_pct = tolerance_pct
        self._auto_close_days = auto_close_days

    def should_close(
        self,
        position: Position,
        current_price: Decimal,
        cycle: Cycle | None = None,
        current_time=None,
    ) -> bool:
        # Check price target first (most common case, no cycle lookup needed)
        target_price = self.get_target_price(position)
        tolerance = target_price * (self._tolerance_pct / 100)

        if position.side == PositionSide.BUY:
            # Buy side loses when price drops, close when price rises back
            if current_price >= target_price - tolerance:
                return True
        else:
            # Sell side loses when price rises, close when price drops back
            if current_price <= target_price + tolerance:
                return True

        # Check auto-close by cycle age (only if price target not met)
        if self._auto_close_days is not None and cycle is not None and current_time is not None:
            age = current_time - cycle.created_at
            if age >= timedelta(days=self._auto_close_days):
                return True

        return False

    def get_target_price(self, position: Position) -> Decimal:
        """Calculate target price based on avg_price and target_pct"""
        avg_price = position.avg_price

        if position.side == PositionSide.BUY:
            # Buy side: target is above avg_price for profit, below for loss
            return avg_price * (1 + self._target_pct / 100)
        else:
            # Sell side: target is below avg_price for profit, above for loss
            return avg_price * (1 - self._target_pct / 100)
