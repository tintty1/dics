"""CycleManager - manages cycle lifecycle and state"""

import uuid
from datetime import datetime
from decimal import Decimal

from dics.domain.entities import Cycle, Position
from dics.domain.value_objects import CycleStatus, POC, PositionSide, PositionStatus
from dics.ports.repository import CycleRepository, PositionRepository


class CycleManager:
    """Manages cycle creation, updates, and queries"""

    def __init__(
        self,
        cycle_repository: CycleRepository,
        position_repository: PositionRepository,
    ) -> None:
        self._cycle_repo = cycle_repository
        self._position_repo = position_repository

    # Queries

    def get_open_cycles(self, pair: str) -> list[Cycle]:
        """Get all open cycles for a pair"""
        return self._cycle_repo.get_open_by_pair(pair)

    def get_cycle(self, cycle_id: str) -> Cycle | None:
        """Get cycle by ID"""
        return self._cycle_repo.get(cycle_id)

    def get_open_cycle_count(self, pair: str) -> int:
        """Count open cycles for a pair"""
        return len(self.get_open_cycles(pair))

    def get_total_reserved(self, pair: str) -> tuple[Decimal, Decimal]:
        """Get total reserved amounts across all open cycles.

        Returns:
            Tuple of (reserved_base, reserved_quote)
        """
        open_cycles = self.get_open_cycles(pair)
        reserved_base = sum((c.reserved_base for c in open_cycles), Decimal("0"))
        reserved_quote = sum((c.reserved_quote for c in open_cycles), Decimal("0"))
        return (reserved_base, reserved_quote)

    def get_last_cycle(self, pair: str) -> Cycle | None:
        """Get most recently opened cycle for a pair"""
        return self._cycle_repo.get_last_by_pair(pair)

    def get_positions_awaiting_profit(self, pair: str) -> list[Position]:
        """Get virtual positions waiting for profit target"""
        return self._position_repo.get_virtual_by_pair(pair)

    def get_virtual_positions(self, pair: str) -> list[Position]:
        """Get virtual positions (alias for get_positions_awaiting_profit)"""
        return self._position_repo.get_virtual_by_pair(pair)

    def get_open_positions(self, pair: str) -> list[Position]:
        """Get positions with status OPEN (have trades, at loss)"""
        return self._position_repo.get_by_status(pair, PositionStatus.OPEN)

    def get_positions_awaiting_breakeven(self, pair: str) -> list[Position]:
        """Get positions that took profit, waiting for breakeven close"""
        return self._position_repo.get_awaiting_breakeven_by_pair(pair)

    # Commands

    def create_cycle(
        self,
        pair: str,
        poc: POC,
        buy_quantity: Decimal,
        sell_quantity: Decimal,
        reserved_base: Decimal,
        reserved_quote: Decimal,
        timestamp: datetime,
    ) -> Cycle:
        """Create new cycle with virtual positions at POC.

        Args:
            pair: Trading pair
            poc: Point of Control
            buy_quantity: BTC quantity for buy-side position
            sell_quantity: BTC quantity for sell-side position
            reserved_base: BTC reserved for this cycle (for buy-side to sell)
            reserved_quote: USDT reserved for this cycle (for sell-side to spend)
            timestamp: Creation time
        """
        cycle_id = str(uuid.uuid4())

        # Create buy-side position (virtual long)
        buy_position = Position(
            id=str(uuid.uuid4()),
            cycle_id=cycle_id,
            side=PositionSide.BUY,
            entry_price=poc.price,
            quantity=buy_quantity,
            status=PositionStatus.VIRTUAL,
        )

        # Create sell-side position (virtual short)
        sell_position = Position(
            id=str(uuid.uuid4()),
            cycle_id=cycle_id,
            side=PositionSide.SELL,
            entry_price=poc.price,
            quantity=sell_quantity,
            status=PositionStatus.VIRTUAL,
        )

        # Create cycle with reservation tracking
        cycle = Cycle(
            id=cycle_id,
            pair=pair,
            poc=poc.price,
            created_at=timestamp,
            status=CycleStatus.OPEN,
            buy_side=buy_position,
            sell_side=sell_position,
            reserved_base=reserved_base,
            reserved_quote=reserved_quote,
        )

        # Persist
        self._cycle_repo.save(cycle)
        self._position_repo.save(buy_position)
        self._position_repo.save(sell_position)

        return cycle

    def record_profit_taken(
        self,
        position: Position,
        profit: Decimal,
    ) -> Position:
        """
        Record that a position hit profit target.

        When one side takes profit, the other side becomes the loser
        and transitions from VIRTUAL to OPEN.
        """
        if position.side == PositionSide.BUY:
            position.profit_quote = profit
        else:
            position.profit_base = profit

        position.status = PositionStatus.PROFIT_TAKEN
        self._position_repo.update(position)

        # Mark the losing side as OPEN
        cycle = self._cycle_repo.get(position.cycle_id)
        if cycle:
            if position.side == PositionSide.BUY:
                losing_side = cycle.sell_side
            else:
                losing_side = cycle.buy_side

            if losing_side and losing_side.status == PositionStatus.VIRTUAL:
                losing_side.status = PositionStatus.OPEN
                self._position_repo.update(losing_side)

        return position

    def record_breakeven_close(self, position: Position) -> Position:
        """Record that a position closed at breakeven (POC)"""
        position.status = PositionStatus.CLOSED_BREAKEVEN
        self._position_repo.update(position)
        return position

    def record_manual_close(self, position: Position, loss: Decimal) -> Position:
        """Record that a stuck position was manually closed"""
        if position.side == PositionSide.BUY:
            position.profit_quote = -loss
        else:
            position.profit_base = -loss

        position.status = PositionStatus.CLOSED_MANUAL
        self._position_repo.update(position)
        return position

    def update_position(self, position: Position) -> None:
        """Update a position in the repository"""
        self._position_repo.update(position)

    def complete_cycle_if_done(self, cycle: Cycle, timestamp: datetime) -> Cycle | None:
        """Check if both sides closed, mark complete if so"""
        if cycle.is_complete():
            cycle.status = CycleStatus.COMPLETED
            cycle.completed_at = timestamp
            self._cycle_repo.update(cycle)
            return cycle
        return None

    def close_cycle_manual(self, cycle: Cycle, timestamp: datetime) -> Cycle:
        """Mark cycle as manually closed"""
        cycle.status = CycleStatus.CLOSED_MANUAL
        cycle.completed_at = timestamp
        self._cycle_repo.update(cycle)
        return cycle
