"""NoAveragingPolicy - never averages into positions."""

from decimal import Decimal

from dics.config import Config
from dics.domain import Position, PriceUpdate
from dics.ports import AveragingPolicy


class NoAveragingPolicy(AveragingPolicy):
    """Never averages into losing positions."""

    def __init__(self, config: Config):
        self.config = config

    def should_average_in(
        self,
        position: Position,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> bool:
        """Never average in."""
        return False

    def get_quantity(
        self,
        position: Position,
        current_price: Decimal,
    ) -> Decimal:
        """Return zero quantity since we never average."""
        return Decimal("0")
