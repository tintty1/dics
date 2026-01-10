"""Domain value objects - immutable, no identity."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class POC:
    """Point of Control - price level with highest trading volume."""

    price: Decimal
    calculated_at: datetime
    lookback_start: datetime
    lookback_end: datetime
    volume: Decimal


@dataclass(frozen=True)
class PriceUpdate:
    """A price update event from the data feed."""

    pair: str
    price: Decimal  # Current price in candle simulation
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    open_timestamp: datetime
    timestamp: datetime  # Current simulated time within candle
