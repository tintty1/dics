"""Notifier port - abstraction for notifications"""

from abc import ABC, abstractmethod
from decimal import Decimal

from dics.domain.entities import Cycle, Position


class Notifier(ABC):
    """Abstract notification interface"""

    @abstractmethod
    def notify_cycle_opened(self, cycle: Cycle) -> None:
        """Notify that a new cycle was opened"""
        ...

    @abstractmethod
    def notify_profit_taken(self, position: Position, profit: Decimal) -> None:
        """Notify that a position hit profit target"""
        ...

    @abstractmethod
    def notify_breakeven_closed(self, position: Position) -> None:
        """Notify that a position closed at breakeven"""
        ...

    @abstractmethod
    def notify_cycle_completed(self, cycle: Cycle) -> None:
        """Notify that a cycle completed (both sides closed)"""
        ...

    @abstractmethod
    def notify_error(self, error: Exception, context: str) -> None:
        """Notify of an error"""
        ...
