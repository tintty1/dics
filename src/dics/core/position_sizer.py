"""PositionSizer - determines trade sizes based on inventory and open cycles"""

from decimal import Decimal

from dics.config import StrategyConfig
from dics.core.cycle_manager import CycleManager
from dics.core.inventory_manager import InventoryManager


class PositionSizer:
    """Determines trade sizes based on available inventory and open cycles"""

    def __init__(
        self,
        inventory_manager: InventoryManager,
        cycle_manager: CycleManager,
        config: StrategyConfig,
    ) -> None:
        self._inventory_manager = inventory_manager
        self._cycle_manager = cycle_manager
        self._config = config

    def calculate_size(self, pair: str) -> tuple[Decimal, Decimal]:
        """
        Calculate position size for new cycle.

        Uses formula: available_inventory / (max_cycles - open_cycles)

        Returns:
            Tuple of (base_quantity, quote_equivalent)
            For buy-side, quote is used; for sell-side, base is used.
        """
        open_cycles = self._cycle_manager.get_open_cycle_count(pair)
        available_slots = self._config.max_cycles - open_cycles

        if available_slots <= 0:
            return (Decimal("0"), Decimal("0"))

        available_base = self._inventory_manager.get_available_base(pair)
        available_quote = self._inventory_manager.get_available_quote(pair)

        # Get inventory to check reserves
        inventory = self._inventory_manager.get_inventory(pair)
        if inventory is None:
            return (Decimal("0"), Decimal("0"))

        # Calculate allocatable amounts (above reserve)
        allocatable_base = available_base - inventory.base_reserve
        allocatable_quote = available_quote - inventory.quote_reserve

        if allocatable_base <= 0 or allocatable_quote <= 0:
            return (Decimal("0"), Decimal("0"))

        # Divide by available slots
        base_per_cycle = allocatable_base / available_slots
        quote_per_cycle = allocatable_quote / available_slots

        return (base_per_cycle, quote_per_cycle)

    def can_open_cycle(self, pair: str) -> bool:
        """Check if we have capacity and inventory for a new cycle"""
        open_cycles = self._cycle_manager.get_open_cycle_count(pair)

        if open_cycles >= self._config.max_cycles:
            return False

        base_size, quote_size = self.calculate_size(pair)
        return base_size > 0 and quote_size > 0
