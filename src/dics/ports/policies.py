"""Strategy policies - pluggable decision points"""

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal

from dics.domain.entities import Cycle, Position
from dics.domain.value_objects import PriceUpdate


class CycleOpenPolicy(ABC):
    """Decides when to open a new cycle"""

    @abstractmethod
    def should_open(
        self,
        pair: str,
        current_price: Decimal,
        last_cycle: Cycle | None,
    ) -> bool:
        """Return True if a new cycle should be opened"""
        ...


class AveragingPolicy(ABC):
    """Decides when to add a trade to a losing position (average in)"""

    @abstractmethod
    def should_average_in(
        self,
        position: Position,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> bool:
        """Return True if we should add a trade to this losing position"""
        ...

    @abstractmethod
    def get_quantity(
        self,
        position: Position,
        current_price: Decimal,
    ) -> Decimal:
        """Calculate quantity for the averaging trade"""
        ...


class CloseLosingSidePolicy(ABC):
    """Decides when to close the losing side of a cycle"""

    @abstractmethod
    def should_close(
        self,
        position: Position,
        current_price: Decimal,
        cycle: Cycle | None = None,
        current_time: datetime | None = None,
    ) -> bool:
        """Return True if the losing position should be closed"""
        ...

    @abstractmethod
    def get_target_price(self, position: Position) -> Decimal:
        """Get the target price for closing this position"""
        ...
