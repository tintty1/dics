"""Data feed port - abstraction for price and trade data"""

from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal

from dics.domain.value_objects import PriceUpdate, TradeData


class DataFeed(ABC):
    """Abstract data feed interface for price and trade data"""

    @abstractmethod
    def subscribe_price(
        self,
        pair: str,
        callback: Callable[[PriceUpdate], None],
    ) -> None:
        """Subscribe to real-time price updates"""
        ...

    @abstractmethod
    def unsubscribe_price(self, pair: str) -> None:
        """Unsubscribe from price updates"""
        ...

    @abstractmethod
    def get_current_price(self, pair: str) -> Decimal:
        """Get current price for a pair"""
        ...

    @abstractmethod
    def get_trades(
        self,
        pair: str,
        start: datetime,
        end: datetime,
    ) -> list[TradeData]:
        """Get historical trades for volume profile calculation"""
        ...
