"""Domain entities - core business objects with identity"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

from dics.domain.value_objects import (
    CycleStatus,
    PositionSide,
    PositionStatus,
    TradeSide,
)


@dataclass
class Trade:
    """An executed trade on the exchange"""

    id: str
    position_id: str
    pair: str
    side: TradeSide
    price: Decimal
    quantity: Decimal
    fee: Decimal
    fee_asset: str
    executed_at: datetime
    exchange_order_id: str | None = None  # None for backtest


@dataclass
class Position:
    """One side of a cycle (buy or sell)"""

    id: str
    cycle_id: str
    side: PositionSide
    entry_price: Decimal  # Initial POC price
    quantity: Decimal  # Size in base asset
    status: PositionStatus = PositionStatus.VIRTUAL

    # Multiple trades for averaging down/up
    trades: list["Trade"] = field(default_factory=list)

    # Profit tracking
    profit_quote: Decimal | None = None  # For buy-side (USDT profit)
    profit_base: Decimal | None = None  # For sell-side (extra BTC)

    @property
    def avg_price(self) -> Decimal:
        """Average price across all trades, or entry_price if no trades"""
        if not self.trades:
            return self.entry_price
        total_cost = sum(t.price * t.quantity for t in self.trades)
        total_qty = sum(t.quantity for t in self.trades)
        return total_cost / total_qty if total_qty else self.entry_price

    def is_open(self) -> bool:
        """Position is open if not closed in any way"""
        return self.status in {PositionStatus.VIRTUAL, PositionStatus.OPEN}


@dataclass
class Cycle:
    """A complete trading cycle with two opposing positions"""

    id: str
    pair: str
    poc: Decimal  # Point of Control price
    created_at: datetime
    status: CycleStatus = CycleStatus.OPEN

    buy_side: Position | None = None
    sell_side: Position | None = None

    completed_at: datetime | None = None

    def is_open(self) -> bool:
        """Check if cycle is still open"""
        return self.status == CycleStatus.OPEN

    def is_complete(self) -> bool:
        """Check if both sides are closed"""
        if self.buy_side is None or self.sell_side is None:
            return False

        return not self.buy_side.is_open() and not self.sell_side.is_open()


@dataclass
class Inventory:
    """Tracked inventory for a trading pair"""

    id: str
    pair: str
    base_asset: str  # e.g., "BTC"
    quote_asset: str  # e.g., "USDT"

    # Total inventory (includes locked in cycles)
    base_total: Decimal
    quote_total: Decimal

    # Available (not locked in open cycles)
    base_available: Decimal
    quote_available: Decimal

    # Reserved minimums
    base_reserve: Decimal = Decimal("0")
    quote_reserve: Decimal = Decimal("0")

    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def can_allocate_base(self, amount: Decimal) -> bool:
        """Check if we can allocate base asset without hitting reserve"""
        return (self.base_available - amount) >= self.base_reserve

    def can_allocate_quote(self, amount: Decimal) -> bool:
        """Check if we can allocate quote asset without hitting reserve"""
        return (self.quote_available - amount) >= self.quote_reserve
