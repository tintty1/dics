"""In-memory repositories for backtesting."""

from dics.domain import (
    Cycle,
    CycleStatus,
    Inventory,
    Position,
    PositionStatus,
    Trade,
)
from dics.ports import (
    CycleRepository,
    InventoryRepository,
    PositionRepository,
    TradeRepository,
)


class InMemoryCycleRepository(CycleRepository):
    """In-memory cycle storage for backtesting."""

    def __init__(self):
        self._cycles: dict[str, Cycle] = {}

    def save(self, cycle: Cycle) -> None:
        """Save a new cycle."""
        self._cycles[cycle.id] = cycle

    def get(self, cycle_id: str) -> Cycle | None:
        """Get a cycle by ID."""
        return self._cycles.get(cycle_id)

    def get_open_by_pair(self, pair: str) -> list[Cycle]:
        """Get all open cycles for a pair."""
        return [c for c in self._cycles.values() if c.pair == pair and c.status == CycleStatus.OPEN]

    def get_last_by_pair(self, pair: str) -> Cycle | None:
        """Get the most recent cycle for a pair."""
        pair_cycles = [c for c in self._cycles.values() if c.pair == pair]
        if not pair_cycles:
            return None
        return max(pair_cycles, key=lambda c: c.created_at)

    def update(self, cycle: Cycle) -> None:
        """Update an existing cycle."""
        self._cycles[cycle.id] = cycle

    def get_all(self) -> list[Cycle]:
        """Get all cycles (for analysis)."""
        return list(self._cycles.values())

    def get_completed(self, pair: str | None = None) -> list[Cycle]:
        """Get completed cycles, optionally filtered by pair."""
        cycles = [c for c in self._cycles.values() if c.status == CycleStatus.COMPLETED]
        if pair:
            cycles = [c for c in cycles if c.pair == pair]
        return cycles


class InMemoryPositionRepository(PositionRepository):
    """In-memory position storage for backtesting."""

    def __init__(self):
        self._positions: dict[str, Position] = {}

    def save(self, position: Position) -> None:
        """Save a new position."""
        self._positions[position.id] = position

    def get(self, position_id: str) -> Position | None:
        """Get a position by ID."""
        return self._positions.get(position_id)

    def get_by_status(self, pair: str, status: PositionStatus) -> list[Position]:
        """Get positions by status for a pair."""
        return [p for p in self._positions.values() if p.pair == pair and p.status == status]

    def get_virtual_by_pair(self, pair: str) -> list[Position]:
        """Get all virtual positions for a pair."""
        return self.get_by_status(pair, PositionStatus.VIRTUAL)

    def get_open_by_pair(self, pair: str) -> list[Position]:
        """Get all open (losing) positions for a pair."""
        return self.get_by_status(pair, PositionStatus.OPEN)

    def update(self, position: Position) -> None:
        """Update an existing position."""
        self._positions[position.id] = position

    def get_all(self) -> list[Position]:
        """Get all positions (for analysis)."""
        return list(self._positions.values())


class InMemoryTradeRepository(TradeRepository):
    """In-memory trade storage for backtesting."""

    def __init__(self):
        self._trades: dict[str, Trade] = {}
        self._by_position: dict[str, list[str]] = {}

    def save(self, trade: Trade) -> None:
        """Save a new trade."""
        self._trades[trade.id] = trade

        if trade.position_id not in self._by_position:
            self._by_position[trade.position_id] = []
        self._by_position[trade.position_id].append(trade.id)

    def get_by_position(self, position_id: str) -> list[Trade]:
        """Get all trades for a position."""
        trade_ids = self._by_position.get(position_id, [])
        return [self._trades[tid] for tid in trade_ids if tid in self._trades]

    def get_all(self) -> list[Trade]:
        """Get all trades (for analysis)."""
        return list(self._trades.values())


class InMemoryInventoryRepository(InventoryRepository):
    """In-memory inventory storage for backtesting."""

    def __init__(self):
        self._inventories: dict[str, Inventory] = {}

    def save(self, inventory: Inventory) -> None:
        """Save a new inventory."""
        self._inventories[inventory.pair] = inventory

    def get(self, pair: str) -> Inventory | None:
        """Get inventory for a pair."""
        return self._inventories.get(pair)

    def update(self, inventory: Inventory) -> None:
        """Update an existing inventory."""
        self._inventories[inventory.pair] = inventory

    def get_all(self) -> list[Inventory]:
        """Get all inventories (for analysis)."""
        return list(self._inventories.values())
