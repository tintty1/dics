"""Notifier port - notification abstraction."""

from abc import ABC, abstractmethod
from decimal import Decimal

from dics.domain import Cycle, Position


class Notifier(ABC):
    """Abstract interface for notifications."""

    @abstractmethod
    def notify_cycle_opened(self, cycle: Cycle) -> None:
        """Notify that a new cycle was opened."""
        ...

    @abstractmethod
    def notify_profit_taken(self, position: Position, profit: Decimal) -> None:
        """Notify that a position took profit."""
        ...

    @abstractmethod
    def notify_position_closed(self, position: Position) -> None:
        """Notify that a losing position was closed."""
        ...

    @abstractmethod
    def notify_cycle_completed(self, cycle: Cycle) -> None:
        """Notify that a cycle was completed."""
        ...

    @abstractmethod
    def notify_error(self, error: Exception, context: str) -> None:
        """Notify of an error."""
        ...
