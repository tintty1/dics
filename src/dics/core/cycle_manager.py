"""CycleManager - manages cycle lifecycle and position state."""

import uuid
from datetime import datetime
from decimal import Decimal

from dics.domain import (
    Cycle,
    CycleStatus,
    Position,
    PositionSide,
    PositionStatus,
    Trade,
)
from dics.ports import CycleRepository, PositionRepository


class CycleManager:
    """Manages cycle lifecycle and position state."""

    def __init__(
        self,
        cycle_repository: CycleRepository,
        position_repository: PositionRepository,
    ):
        self.cycle_repo = cycle_repository
        self.position_repo = position_repository

    def create_cycle(
        self,
        pair: str,
        poc: Decimal,
        buy_qty: Decimal,
        sell_qty: Decimal,
        timestamp: datetime,
    ) -> Cycle:
        """Create a new cycle with two virtual positions at POC."""
        cycle_id = str(uuid.uuid4())

        # Create buy-side position (profits when price rises)
        buy_position = Position(
            id=str(uuid.uuid4()),
            cycle_id=cycle_id,
            pair=pair,
            side=PositionSide.BUY,
            entry_price=poc,
            quantity=buy_qty,
            status=PositionStatus.VIRTUAL,
            created_at=timestamp,
        )

        # Create sell-side position (profits when price falls)
        sell_position = Position(
            id=str(uuid.uuid4()),
            cycle_id=cycle_id,
            pair=pair,
            side=PositionSide.SELL,
            entry_price=poc,
            quantity=sell_qty,
            status=PositionStatus.VIRTUAL,
            created_at=timestamp,
        )

        cycle = Cycle(
            id=cycle_id,
            pair=pair,
            poc=poc,
            created_at=timestamp,
            status=CycleStatus.OPEN,
            buy_side=buy_position,
            sell_side=sell_position,
        )

        # Persist
        self.cycle_repo.save(cycle)
        self.position_repo.save(buy_position)
        self.position_repo.save(sell_position)

        return cycle

    def get_last_cycle(self, pair: str) -> Cycle | None:
        """Get the most recent cycle for a pair."""
        return self.cycle_repo.get_last_by_pair(pair)

    def get_open_cycles(self, pair: str) -> list[Cycle]:
        """Get all open cycles for a pair."""
        return self.cycle_repo.get_open_by_pair(pair)

    def get_virtual_positions(self, pair: str) -> list[Position]:
        """Get all virtual positions for a pair."""
        return self.position_repo.get_virtual_by_pair(pair)

    def get_open_positions(self, pair: str) -> list[Position]:
        """Get all open (losing) positions for a pair."""
        return self.position_repo.get_open_by_pair(pair)

    def mark_profit_taken(
        self,
        position: Position,
        timestamp: datetime,
    ) -> None:
        """Mark a position as having taken profit (winner)."""
        position.status = PositionStatus.PROFIT_TAKEN
        position.closed_at = timestamp
        self.position_repo.update(position)

    def mark_position_open(
        self,
        position: Position,
    ) -> None:
        """Mark a virtual position as open (loser, waiting to close)."""
        position.status = PositionStatus.OPEN
        self.position_repo.update(position)

    def mark_position_closed(
        self,
        position: Position,
        timestamp: datetime,
    ) -> None:
        """Mark a losing position as closed."""
        position.status = PositionStatus.CLOSED
        position.closed_at = timestamp
        self.position_repo.update(position)

    def complete_cycle_if_done(
        self,
        cycle: Cycle,
        timestamp: datetime,
    ) -> bool:
        """Check if cycle is complete and mark it if so. Returns True if completed."""
        if cycle.is_complete:
            cycle.status = CycleStatus.COMPLETED
            cycle.completed_at = timestamp
            self.cycle_repo.update(cycle)
            return True
        return False

    def add_trade_to_position(
        self,
        position: Position,
        trade: Trade,
    ) -> None:
        """Add a trade to a position."""
        position.trades.append(trade)
        self.position_repo.update(position)
