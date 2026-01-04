"""Domain events - signals of things that happened"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from dics.domain.entities import Cycle, Position, Trade


@dataclass(frozen=True)
class CycleOpened:
    """Emitted when a new cycle is created"""

    cycle: Cycle
    timestamp: datetime


@dataclass(frozen=True)
class PositionProfitTaken:
    """Emitted when a position hits profit target"""

    position: Position
    trade: Trade
    profit: Decimal  # USDT for buy-side, BTC for sell-side
    timestamp: datetime


@dataclass(frozen=True)
class PositionClosedBreakeven:
    """Emitted when a position closes at breakeven (POC)"""

    position: Position
    trade: Trade
    timestamp: datetime


@dataclass(frozen=True)
class PositionClosedManual:
    """Emitted when a stuck position is manually closed"""

    position: Position
    trade: Trade
    loss: Decimal  # Realized loss
    timestamp: datetime


@dataclass(frozen=True)
class CycleCompleted:
    """Emitted when both sides of a cycle are closed"""

    cycle: Cycle
    total_profit_quote: Decimal  # USDT profit
    total_profit_base: Decimal  # BTC profit
    timestamp: datetime
