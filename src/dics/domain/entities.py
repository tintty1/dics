"""Domain entities - have identity and mutable state."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from dics.domain.enums import CycleStatus, PositionSide, PositionStatus, TradeSide


@dataclass
class Trade:
    """An executed trade on the exchange."""

    id: str
    position_id: str
    pair: str
    side: TradeSide
    price: Decimal
    quantity: Decimal
    fee: Decimal
    fee_asset: str
    executed_at: datetime
    exchange_order_id: str | None = None

    @property
    def value(self) -> Decimal:
        """Total value of trade in quote asset (price * quantity)."""
        return self.price * self.quantity


@dataclass
class Position:
    """One side of a cycle (buy or sell). Can have multiple trades (averaging)."""

    id: str
    cycle_id: str
    pair: str
    side: PositionSide
    entry_price: Decimal  # Initial POC price
    quantity: Decimal  # Size in base asset
    status: PositionStatus = PositionStatus.VIRTUAL
    trades: list[Trade] = field(default_factory=list)
    created_at: datetime | None = None
    closed_at: datetime | None = None

    @property
    def avg_price(self) -> Decimal:
        """Weighted average price across all trades."""
        if not self.trades:
            return self.entry_price

        total_value = Decimal("0")
        total_qty = Decimal("0")

        for trade in self.trades:
            total_value += trade.price * trade.quantity
            total_qty += trade.quantity

        if total_qty == 0:
            return self.entry_price

        return total_value / total_qty

    @property
    def total_quantity(self) -> Decimal:
        """Total quantity across all trades."""
        if not self.trades:
            return self.quantity
        return sum((t.quantity for t in self.trades), Decimal("0"))

    @property
    def is_closed(self) -> bool:
        """Check if position is in a closed state."""
        return self.status in (
            PositionStatus.PROFIT_TAKEN,
            PositionStatus.CLOSED,
            PositionStatus.CLOSED_MANUAL,
        )


@dataclass
class Cycle:
    """A complete trading cycle with two opposing positions."""

    id: str
    pair: str
    poc: Decimal  # Point of Control price
    created_at: datetime
    status: CycleStatus = CycleStatus.OPEN
    buy_side: Position | None = None
    sell_side: Position | None = None
    completed_at: datetime | None = None

    @property
    def is_complete(self) -> bool:
        """Check if both sides are closed."""
        if self.buy_side is None or self.sell_side is None:
            return False
        return self.buy_side.is_closed and self.sell_side.is_closed


@dataclass
class Inventory:
    """Tracks real and virtual balance for a trading pair.

    The virtual inventories represent what each side "holds":
    - Buy-side holds USDT (virtually buys BTC and profits by selling BTC when price rises)
    - Sell-side holds BTC (virtually sells BTC and profits by buying BTC when price falls)

    The pending fields track assets from incomplete cycles:
    - When buy-side takes profit, the quote received is "pending" until cycle completes
    - When sell-side takes profit, the base received is "pending" until cycle completes

    INVARIANT: Virtual inventories sum to real balance:
    - buy_side_quote_virtual + sell_side_quote_virtual = quote_real
    - buy_side_base_virtual + sell_side_base_virtual = base_real
    """

    id: str
    pair: str
    base_asset: str  # e.g., "BTC"
    quote_asset: str  # e.g., "USDT"

    # Real balance (actual assets owned)
    base_real: Decimal
    quote_real: Decimal

    # Virtual inventory per side (what each side "holds")
    # Buy-side: holds quote, will sell base if price rises
    buy_side_base_virtual: Decimal = Decimal("0")
    buy_side_quote_virtual: Decimal = Decimal("0")
    # Sell-side: holds base, will buy base if price falls
    sell_side_base_virtual: Decimal = Decimal("0")
    sell_side_quote_virtual: Decimal = Decimal("0")

    # Pending assets from incomplete cycles (locked until cycle completes)
    # When buy-side profits, quote is pending; when sell-side profits, base is pending
    buy_side_pending_quote: Decimal = Decimal("0")
    sell_side_pending_base: Decimal = Decimal("0")

    @property
    def total_base_virtual(self) -> Decimal:
        """Total base asset in virtual inventories (should equal base_real)."""
        return self.buy_side_base_virtual + self.sell_side_base_virtual

    @property
    def total_quote_virtual(self) -> Decimal:
        """Total quote asset in virtual inventories (should equal quote_real)."""
        return self.buy_side_quote_virtual + self.sell_side_quote_virtual

    @property
    def available_base(self) -> Decimal:
        """Base asset available for new cycles.

        Available = sell_side base minus any pending from incomplete cycles.
        Returns 0 if would be negative.
        """
        available = self.sell_side_base_virtual - self.sell_side_pending_base
        return max(Decimal("0"), available)

    @property
    def available_quote(self) -> Decimal:
        """Quote asset available for new cycles.

        Available = buy_side quote minus any pending from incomplete cycles.
        Returns 0 if would be negative.
        """
        available = self.buy_side_quote_virtual - self.buy_side_pending_quote
        return max(Decimal("0"), available)

    def has_sufficient_balance(
        self,
        base_needed: Decimal,
        quote_needed: Decimal,
    ) -> bool:
        """Check if there's sufficient balance to open a new cycle."""
        return (
            self.available_base >= base_needed
            and self.available_quote >= quote_needed
            and self.base_real > Decimal("0")
            and self.quote_real > Decimal("0")
        )

    def check_invariants(self, tolerance: Decimal = Decimal("0.00000001")) -> None:
        """Verify inventory invariants hold.

        Raises AssertionError if invariants are violated.
        """
        # Note: base_real and quote_real can go negative in backtest due to
        # price changes between cycle open and close. The actual protection
        # is in can_open_cycle() which prevents opening new cycles when
        # real balance is non-positive.

        # Virtual sums must equal real balances
        base_diff = abs(self.total_base_virtual - self.base_real)
        quote_diff = abs(self.total_quote_virtual - self.quote_real)

        if base_diff > tolerance:
            raise AssertionError(
                f"Base invariant violated: virtual sum ({self.total_base_virtual}) "
                f"!= real ({self.base_real}), diff={base_diff}"
            )

        if quote_diff > tolerance:
            raise AssertionError(
                f"Quote invariant violated: virtual sum ({self.total_quote_virtual}) "
                f"!= real ({self.quote_real}), diff={quote_diff}"
            )

        if quote_diff > tolerance:
            raise AssertionError(
                f"Quote invariant violated: virtual sum ({self.total_quote_virtual}) "
                f"!= real ({self.quote_real}), diff={quote_diff}"
            )
