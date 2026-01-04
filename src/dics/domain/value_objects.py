"""Value objects - immutable domain primitives"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum


class CycleStatus(Enum):
    """Status of a trading cycle"""

    OPEN = "open"
    COMPLETED = "completed"
    CLOSED_MANUAL = "closed_manual"


class PositionStatus(Enum):
    """Status of a position within a cycle"""

    VIRTUAL = "virtual"  # Cycle opened, no real trade yet
    OPEN = "open"  # Real trade(s) executed, position at loss
    PROFIT_TAKEN = "profit_taken"  # Hit target, closed with profit
    CLOSED_BREAKEVEN = "closed_breakeven"  # Returned to avg price
    CLOSED_MANUAL = "closed_manual"  # Manually closed (stuck)


class PositionSide(Enum):
    """Which side of the cycle this position represents"""

    BUY = "buy"  # Long side, profits in quote asset (USDT)
    SELL = "sell"  # Short side, profits in base asset (BTC)


class TradeSide(Enum):
    """Direction of a trade execution"""

    BUY = "buy"
    SELL = "sell"


@dataclass(frozen=True)
class POC:
    """Point of Control - price level with highest volume"""

    price: Decimal
    calculated_at: datetime
    lookback_start: datetime
    lookback_end: datetime
    volume: Decimal  # Total volume at POC level


@dataclass(frozen=True)
class PriceUpdate:
    """Real-time price update from data feed"""

    pair: str
    price: Decimal
    timestamp: datetime


@dataclass(frozen=True)
class TradeData:
    """Raw trade data for volume profile calculation"""

    price: Decimal
    quantity: Decimal
    timestamp: datetime
