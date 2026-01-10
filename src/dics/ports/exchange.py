"""Exchange port - trade execution abstraction."""

from abc import ABC, abstractmethod
from decimal import Decimal

from dics.domain import Trade, TradeSide


class Exchange(ABC):
    """Abstract interface for trade execution."""

    @abstractmethod
    def place_market_order(
        self,
        pair: str,
        side: TradeSide,
        quantity: Decimal,
        expected_price: Decimal | None = None,
    ) -> Trade:
        """Execute a market order and return the filled trade.

        Args:
            pair: Trading pair (e.g., "BTCUSDT")
            side: BUY or SELL
            quantity: Amount of base asset to trade
            expected_price: Expected execution price. For backtesting, this is
                the simulated price at which the order should fill. For live
                trading, this is ignored (market orders fill at market price).
        """
        ...

    @abstractmethod
    def place_limit_order(
        self,
        pair: str,
        side: TradeSide,
        quantity: Decimal,
        price: Decimal,
    ) -> Trade:
        """Place a limit order and return the trade when filled."""
        ...

    @abstractmethod
    def get_balance(self, asset: str) -> Decimal:
        """Get current balance for an asset."""
        ...

    @abstractmethod
    def get_min_quantity(self, pair: str) -> Decimal:
        """Get minimum order quantity for a pair."""
        ...

    @abstractmethod
    def get_quantity_precision(self, pair: str) -> int:
        """Get quantity decimal precision for a pair."""
        ...

    @abstractmethod
    def get_price_precision(self, pair: str) -> int:
        """Get price decimal precision for a pair."""
        ...
