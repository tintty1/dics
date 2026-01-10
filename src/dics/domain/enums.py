"""Domain enums - value objects with no identity."""

from enum import Enum


class CycleStatus(Enum):
    """Status of a trading cycle."""

    OPEN = "open"
    COMPLETED = "completed"
    CLOSED_MANUAL = "closed_manual"


class PositionStatus(Enum):
    """Status of a position within a cycle."""

    VIRTUAL = "virtual"  # No real trade yet
    OPEN = "open"  # Has trades, at loss (waiting to close)
    PROFIT_TAKEN = "profit_taken"  # Winner - closed with profit
    CLOSED = "closed"  # Loser - closed at target
    CLOSED_MANUAL = "closed_manual"  # Manually closed


class PositionSide(Enum):
    """Which side of a cycle this position represents."""

    BUY = "buy"  # Profits when price rises (gains quote asset)
    SELL = "sell"  # Profits when price falls (gains base asset)


class TradeSide(Enum):
    """Direction of an executed trade."""

    BUY = "buy"
    SELL = "sell"
