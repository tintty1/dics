"""Repository ports - persistence abstractions."""

from abc import ABC, abstractmethod

from dics.domain import Cycle, Inventory, Position, PositionStatus, Trade


class CycleRepository(ABC):
    """Abstract interface for cycle persistence."""

    @abstractmethod
    def save(self, cycle: Cycle) -> None:
        """Save a new cycle."""
        ...

    @abstractmethod
    def get(self, cycle_id: str) -> Cycle | None:
        """Get a cycle by ID."""
        ...

    @abstractmethod
    def get_open_by_pair(self, pair: str) -> list[Cycle]:
        """Get all open cycles for a pair."""
        ...

    @abstractmethod
    def get_last_by_pair(self, pair: str) -> Cycle | None:
        """Get the most recent cycle for a pair."""
        ...

    @abstractmethod
    def update(self, cycle: Cycle) -> None:
        """Update an existing cycle."""
        ...


class PositionRepository(ABC):
    """Abstract interface for position persistence."""

    @abstractmethod
    def save(self, position: Position) -> None:
        """Save a new position."""
        ...

    @abstractmethod
    def get(self, position_id: str) -> Position | None:
        """Get a position by ID."""
        ...

    @abstractmethod
    def get_by_status(self, pair: str, status: PositionStatus) -> list[Position]:
        """Get positions by status for a pair."""
        ...

    @abstractmethod
    def get_virtual_by_pair(self, pair: str) -> list[Position]:
        """Get all virtual positions for a pair."""
        ...

    @abstractmethod
    def get_open_by_pair(self, pair: str) -> list[Position]:
        """Get all open (losing) positions for a pair."""
        ...

    @abstractmethod
    def update(self, position: Position) -> None:
        """Update an existing position."""
        ...


class TradeRepository(ABC):
    """Abstract interface for trade persistence."""

    @abstractmethod
    def save(self, trade: Trade) -> None:
        """Save a new trade."""
        ...

    @abstractmethod
    def get_by_position(self, position_id: str) -> list[Trade]:
        """Get all trades for a position."""
        ...


class InventoryRepository(ABC):
    """Abstract interface for inventory persistence."""

    @abstractmethod
    def save(self, inventory: Inventory) -> None:
        """Save a new inventory."""
        ...

    @abstractmethod
    def get(self, pair: str) -> Inventory | None:
        """Get inventory for a pair."""
        ...

    @abstractmethod
    def update(self, inventory: Inventory) -> None:
        """Update an existing inventory."""
        ...
