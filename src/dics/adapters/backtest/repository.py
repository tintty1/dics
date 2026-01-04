"""In-memory repositories for backtesting"""

from dics.domain.entities import Cycle, Inventory, Position, Trade
from dics.domain.value_objects import CycleStatus, PositionStatus
from dics.ports.repository import (
    CycleRepository,
    InventoryRepository,
    PositionRepository,
    TradeRepository,
)


class InMemoryCycleRepository(CycleRepository):
    """In-memory cycle storage for backtesting"""

    def __init__(self) -> None:
        self._cycles: dict[str, Cycle] = {}

    def save(self, cycle: Cycle) -> None:
        self._cycles[cycle.id] = cycle

    def get(self, cycle_id: str) -> Cycle | None:
        return self._cycles.get(cycle_id)

    def get_open_by_pair(self, pair: str) -> list[Cycle]:
        return [c for c in self._cycles.values() if c.pair == pair and c.status == CycleStatus.OPEN]

    def get_last_by_pair(self, pair: str) -> Cycle | None:
        pair_cycles = [c for c in self._cycles.values() if c.pair == pair]
        if not pair_cycles:
            return None
        return max(pair_cycles, key=lambda c: c.created_at)

    def update(self, cycle: Cycle) -> None:
        self._cycles[cycle.id] = cycle

    def get_all(self) -> list[Cycle]:
        """Get all cycles (for stats)"""
        return list(self._cycles.values())


class InMemoryPositionRepository(PositionRepository):
    """In-memory position storage for backtesting"""

    def __init__(self) -> None:
        self._positions: dict[str, Position] = {}
        self._cycle_id_index: dict[str, list[str]] = {}  # cycle_id -> position_ids

    def save(self, position: Position) -> None:
        self._positions[position.id] = position
        if position.cycle_id not in self._cycle_id_index:
            self._cycle_id_index[position.cycle_id] = []
        if position.id not in self._cycle_id_index[position.cycle_id]:
            self._cycle_id_index[position.cycle_id].append(position.id)

    def get(self, position_id: str) -> Position | None:
        return self._positions.get(position_id)

    def get_by_cycle(self, cycle_id: str) -> list[Position]:
        pos_ids = self._cycle_id_index.get(cycle_id, [])
        return [self._positions[pid] for pid in pos_ids if pid in self._positions]

    def get_by_status(self, pair: str, status: PositionStatus) -> list[Position]:
        # Need to join with cycles to filter by pair
        return [p for p in self._positions.values() if p.status == status]

    def get_virtual_by_pair(self, pair: str) -> list[Position]:
        return self.get_by_status(pair, PositionStatus.VIRTUAL)

    def get_awaiting_breakeven_by_pair(self, pair: str) -> list[Position]:
        # Positions that are OPEN (have trades, waiting for breakeven)
        return [p for p in self._positions.values() if p.status == PositionStatus.OPEN]

    def update(self, position: Position) -> None:
        self._positions[position.id] = position


class InMemoryTradeRepository(TradeRepository):
    """In-memory trade storage for backtesting"""

    def __init__(self) -> None:
        self._trades: dict[str, Trade] = {}
        self._position_id_index: dict[str, list[str]] = {}

    def save(self, trade: Trade) -> None:
        self._trades[trade.id] = trade
        if trade.position_id not in self._position_id_index:
            self._position_id_index[trade.position_id] = []
        if trade.id not in self._position_id_index[trade.position_id]:
            self._position_id_index[trade.position_id].append(trade.id)

    def get(self, trade_id: str) -> Trade | None:
        return self._trades.get(trade_id)

    def get_by_position(self, position_id: str) -> list[Trade]:
        trade_ids = self._position_id_index.get(position_id, [])
        return [self._trades[tid] for tid in trade_ids if tid in self._trades]


class InMemoryInventoryRepository(InventoryRepository):
    """In-memory inventory storage for backtesting"""

    def __init__(self) -> None:
        self._inventories: dict[str, Inventory] = {}

    def save(self, inventory: Inventory) -> None:
        self._inventories[inventory.pair] = inventory

    def get(self, pair: str) -> Inventory | None:
        return self._inventories.get(pair)

    def update(self, inventory: Inventory) -> None:
        self._inventories[inventory.pair] = inventory
