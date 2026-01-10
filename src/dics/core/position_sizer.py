"""PositionSizer - calculates dynamic position sizes based on available inventory.

Position sizes are calculated dynamically:
  base_per_cycle = available_base / remaining_slots
  quote_per_cycle = available_quote / remaining_slots

Where:
  remaining_slots = max_open_cycles - open_cycles
  available_base = sell_side available base (not pending in open cycles)
  available_quote = buy_side available quote (not pending in open cycles)
"""

from decimal import Decimal

from dics.config import Config
from dics.core.inventory_manager import InventoryManager
from dics.core.cycle_manager import CycleManager


class PositionSizer:
    """Calculates dynamic position sizes based on available inventory and remaining slots."""

    def __init__(
        self,
        config: Config,
        inventory_manager: InventoryManager,
        cycle_manager: CycleManager,
    ):
        self.config = config
        self.inventory_manager = inventory_manager
        self.cycle_manager = cycle_manager

    def can_open_cycle(self, pair: str) -> bool:
        """Check if we have capacity and inventory for a new cycle."""
        open_cycles = len(self.cycle_manager.get_open_cycles(pair))

        # Check if we have remaining slots
        if open_cycles >= self.config.max_open_cycles_per_pair:
            return False

        # Check if real balances are positive
        inventory = self.inventory_manager.get_inventory(pair)
        if inventory is None:
            return False

        if inventory.base_real <= Decimal("0") or inventory.quote_real <= Decimal("0"):
            return False

        # Check if we have enough inventory
        base_size, quote_size = self.calculate_size(pair)

        # Need positive amounts for both sides
        # Use a small threshold to avoid floating point issues
        min_size = Decimal("0.00000001")
        return base_size > min_size and quote_size > min_size

    def calculate_size(self, pair: str) -> tuple[Decimal, Decimal]:
        """Calculate position sizes for a new cycle.

        Returns (base_per_cycle, quote_per_cycle) where:
          base_per_cycle = available_base / remaining_slots
          quote_per_cycle = available_quote / remaining_slots

        The available_base comes from sell-side (what's available to virtually sell).
        The available_quote comes from buy-side (what's available to virtually buy).
        """
        open_cycles = len(self.cycle_manager.get_open_cycles(pair))
        remaining_slots = self.config.max_open_cycles_per_pair - open_cycles

        if remaining_slots <= 0:
            return Decimal("0"), Decimal("0")

        available_base, available_quote = self.inventory_manager.get_available_balance(pair)

        base_per_cycle = available_base / Decimal(remaining_slots)
        quote_per_cycle = available_quote / Decimal(remaining_slots)

        return base_per_cycle, quote_per_cycle

    def get_remaining_slots(self, pair: str) -> int:
        """Get the number of remaining cycle slots for a pair."""
        open_cycles = len(self.cycle_manager.get_open_cycles(pair))
        return max(0, self.config.max_open_cycles_per_pair - open_cycles)
