"""Policy ports - strategy decision abstractions."""

from abc import ABC, abstractmethod
from decimal import Decimal

from dics.domain import Cycle, Position, PriceUpdate


class CycleOpenPolicy(ABC):
    """Decides when to open a new cycle."""

    @abstractmethod
    def should_open(
        self,
        pair: str,
        current_price: Decimal,
        last_cycle: Cycle | None,
        open_cycles: list[Cycle] | None = None,
        new_poc: Decimal | None = None,
    ) -> bool:
        """Check if a new cycle should be opened.

        Args:
            pair: Trading pair symbol
            current_price: Current market price
            last_cycle: Most recently created cycle (may be closed)
            open_cycles: List of currently open cycles
            new_poc: The POC that would be used for the new cycle
        """
        ...


class AveragingPolicy(ABC):
    """Decides when to average into a losing position."""

    @abstractmethod
    def should_average_in(
        self,
        position: Position,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> bool:
        """Check if should average into position."""
        ...

    @abstractmethod
    def get_quantity(
        self,
        position: Position,
        current_price: Decimal,
    ) -> Decimal:
        """Get quantity to average in with."""
        ...


class CloseLosingSidePolicy(ABC):
    """Decides when to close the losing side."""

    @abstractmethod
    def should_close(
        self,
        position: Position,
        current_price: Decimal,
    ) -> bool:
        """Check if losing position should be closed."""
        ...

    @abstractmethod
    def get_target_price(self, position: Position) -> Decimal:
        """Get the target price for closing."""
        ...
