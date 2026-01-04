"""Repository ports - abstractions for persistence"""

from abc import ABC, abstractmethod

from dics.domain.entities import Cycle, Inventory, Position, Trade
from dics.domain.value_objects import PositionStatus


class CycleRepository(ABC):
    """Repository for Cycle entities"""

    @abstractmethod
    def save(self, cycle: Cycle) -> None:
        """Save a new cycle"""
        ...

    @abstractmethod
    def get(self, cycle_id: str) -> Cycle | None:
        """Get cycle by ID"""
        ...

    @abstractmethod
    def get_open_by_pair(self, pair: str) -> list[Cycle]:
        """Get all open cycles for a pair"""
        ...

    @abstractmethod
    def get_last_by_pair(self, pair: str) -> Cycle | None:
        """Get most recently created cycle for a pair"""
        ...

    @abstractmethod
    def update(self, cycle: Cycle) -> None:
        """Update an existing cycle"""
        ...


class PositionRepository(ABC):
    """Repository for Position entities"""

    @abstractmethod
    def save(self, position: Position) -> None:
        """Save a new position"""
        ...

    @abstractmethod
    def get(self, position_id: str) -> Position | None:
        """Get position by ID"""
        ...

    @abstractmethod
    def get_by_cycle(self, cycle_id: str) -> list[Position]:
        """Get all positions for a cycle"""
        ...

    @abstractmethod
    def get_by_status(self, pair: str, status: PositionStatus) -> list[Position]:
        """Get positions by status for a pair"""
        ...

    @abstractmethod
    def get_virtual_by_pair(self, pair: str) -> list[Position]:
        """Get all virtual (open) positions for a pair"""
        ...

    @abstractmethod
    def get_awaiting_breakeven_by_pair(self, pair: str) -> list[Position]:
        """Get positions that took profit and await breakeven close"""
        ...

    @abstractmethod
    def update(self, position: Position) -> None:
        """Update an existing position"""
        ...


class TradeRepository(ABC):
    """Repository for Trade entities"""

    @abstractmethod
    def save(self, trade: Trade) -> None:
        """Save a new trade"""
        ...

    @abstractmethod
    def get(self, trade_id: str) -> Trade | None:
        """Get trade by ID"""
        ...

    @abstractmethod
    def get_by_position(self, position_id: str) -> list[Trade]:
        """Get all trades for a position"""
        ...


class InventoryRepository(ABC):
    """Repository for Inventory entities"""

    @abstractmethod
    def save(self, inventory: Inventory) -> None:
        """Save a new inventory record"""
        ...

    @abstractmethod
    def get(self, pair: str) -> Inventory | None:
        """Get inventory for a pair"""
        ...

    @abstractmethod
    def update(self, inventory: Inventory) -> None:
        """Update inventory"""
        ...
