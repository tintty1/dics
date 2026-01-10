"""DataFeed port - price and trade data abstraction."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal

from dics.domain import PriceUpdate


class DataFeed(ABC):
    """Abstract interface for price data."""

    @abstractmethod
    async def subscribe_price(
        self,
        pair: str,
    ) -> AsyncIterator[PriceUpdate]:
        """Subscribe to price updates for a pair. Yields PriceUpdate events."""
        ...
        yield  # type: ignore - makes this an async generator

    @abstractmethod
    async def get_current_price(self, pair: str) -> Decimal:
        """Get the current price for a pair."""
        ...

    @abstractmethod
    async def get_candles(
        self,
        pair: str,
        start: datetime,
        end: datetime,
    ) -> list[PriceUpdate]:
        """Get historical candle data for POC calculation."""
        ...
