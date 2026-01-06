"""InventoryManager - tracks real balance per asset"""

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from dics.config import PairInventoryConfig
from dics.domain.entities import Inventory
from dics.ports.repository import InventoryRepository

if TYPE_CHECKING:
    from dics.core.cycle_manager import CycleManager

logger = logging.getLogger(__name__)


class InventoryManager:
    """Tracks real balance per asset.

    Real balance changes only on executed trades.
    Available amounts are computed by subtracting open cycle reservations.
    """

    def __init__(
        self,
        inventory_repository: InventoryRepository,
        cycle_manager: "CycleManager | None" = None,
    ) -> None:
        self._repo = inventory_repository
        self._cycle_manager: "CycleManager | None" = cycle_manager

    def set_cycle_manager(self, cycle_manager: "CycleManager") -> None:
        """Set the cycle manager (for computing reservations).

        This is needed to avoid circular dependency at construction time.
        """
        self._cycle_manager = cycle_manager

    # Queries

    def get_inventory(self, pair: str) -> Inventory | None:
        """Get current inventory for a pair"""
        return self._repo.get(pair)

    def get_real_balance(self, pair: str) -> tuple[Decimal, Decimal]:
        """Get real balance (actual assets owned).

        Returns:
            Tuple of (base_total, quote_total)
        """
        inventory = self.get_inventory(pair)
        if inventory is None:
            return (Decimal("0"), Decimal("0"))
        return (inventory.base_total, inventory.quote_total)

    def get_available(self, pair: str) -> tuple[Decimal, Decimal]:
        """Get available amounts (real balance minus reservations).

        Returns:
            Tuple of (available_base, available_quote)
        """
        inventory = self.get_inventory(pair)
        if inventory is None:
            return (Decimal("0"), Decimal("0"))

        reserved_base = Decimal("0")
        reserved_quote = Decimal("0")

        if self._cycle_manager:
            reserved_base, reserved_quote = self._cycle_manager.get_total_reserved(pair)

        available_base = inventory.base_total - reserved_base
        available_quote = inventory.quote_total - reserved_quote

        return (available_base, available_quote)

    def get_available_base(self, pair: str) -> Decimal:
        """Get available base asset (e.g., BTC)"""
        available_base, _ = self.get_available(pair)
        return available_base

    def get_available_quote(self, pair: str) -> Decimal:
        """Get available quote asset (e.g., USDT)"""
        _, available_quote = self.get_available(pair)
        return available_quote

    def can_open_cycle(self, pair: str, base_qty: Decimal, quote_qty: Decimal) -> bool:
        """Check if enough inventory for new cycle (respecting reserves)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            return False

        available_base, available_quote = self.get_available(pair)

        # Check if we can allocate without going below reserve minimums
        can_allocate_base = (available_base - base_qty) >= inventory.base_reserve
        can_allocate_quote = (available_quote - quote_qty) >= inventory.quote_reserve

        return can_allocate_base and can_allocate_quote

    def is_at_reserve_limit(self, pair: str, asset: str) -> bool:
        """Check if asset is at minimum reserve"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            return True

        available_base, available_quote = self.get_available(pair)

        if asset == inventory.base_asset:
            return available_base <= inventory.base_reserve
        elif asset == inventory.quote_asset:
            return available_quote <= inventory.quote_reserve
        return True

    # Commands (only modify real balance on actual trades)

    def initialize_inventory(
        self,
        pair: str,
        base_asset: str,
        quote_asset: str,
        config: PairInventoryConfig,
    ) -> Inventory:
        """Initialize or reset inventory for a pair"""
        import uuid

        inventory = Inventory(
            id=str(uuid.uuid4()),
            pair=pair,
            base_asset=base_asset,
            quote_asset=quote_asset,
            base_total=config.initial_base,
            quote_total=config.initial_quote,
            base_reserve=config.min_base_reserve,
            quote_reserve=config.min_quote_reserve,
            updated_at=datetime.now(UTC),
        )
        self._repo.save(inventory)
        return inventory

    def add_base(self, pair: str, amount: Decimal) -> None:
        """Add base asset to real balance (from buying BTC)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        logger.debug(
            "ADD_BASE: %s + %s = %s",
            inventory.base_total,
            amount,
            inventory.base_total + amount,
        )
        inventory.base_total += amount
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)

    def add_quote(self, pair: str, amount: Decimal) -> None:
        """Add quote asset to real balance (from selling BTC)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        logger.debug(
            "ADD_QUOTE: %s + %s = %s",
            inventory.quote_total,
            amount,
            inventory.quote_total + amount,
        )
        inventory.quote_total += amount
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)

    def deduct_base(self, pair: str, amount: Decimal) -> None:
        """Deduct base asset from real balance (from selling BTC)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        logger.debug(
            "DEDUCT_BASE: %s - %s = %s",
            inventory.base_total,
            amount,
            inventory.base_total - amount,
        )
        inventory.base_total -= amount
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)

    def deduct_quote(self, pair: str, amount: Decimal) -> None:
        """Deduct quote asset from real balance (from spending USDT)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        logger.debug(
            "DEDUCT_QUOTE: %s - %s = %s",
            inventory.quote_total,
            amount,
            inventory.quote_total - amount,
        )
        inventory.quote_total -= amount
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)
