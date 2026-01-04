"""InventoryManager - tracks inventory per asset"""

from datetime import UTC, datetime
from decimal import Decimal

from dics.config import PairInventoryConfig
from dics.domain.entities import Inventory
from dics.ports.repository import InventoryRepository


class InventoryManager:
    """Tracks inventory per asset, handles allocations and profits"""

    def __init__(
        self,
        inventory_repository: InventoryRepository,
    ) -> None:
        self._repo = inventory_repository

    # Queries

    def get_inventory(self, pair: str) -> Inventory | None:
        """Get current inventory for a pair"""
        return self._repo.get(pair)

    def get_available_base(self, pair: str) -> Decimal:
        """Get available base asset (e.g., BTC)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            return Decimal("0")
        return inventory.base_available

    def get_available_quote(self, pair: str) -> Decimal:
        """Get available quote asset (e.g., USDT)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            return Decimal("0")
        return inventory.quote_available

    def can_open_cycle(self, pair: str, base_qty: Decimal, quote_qty: Decimal) -> bool:
        """Check if enough inventory for new cycle"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            return False

        return (
            inventory.can_allocate_base(base_qty)
            and inventory.can_allocate_quote(quote_qty)
        )

    def is_at_reserve_limit(self, pair: str, asset: str) -> bool:
        """Check if asset is at minimum reserve"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            return True

        if asset == inventory.base_asset:
            return inventory.base_available <= inventory.base_reserve
        elif asset == inventory.quote_asset:
            return inventory.quote_available <= inventory.quote_reserve
        return True

    # Commands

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
            base_available=config.initial_base,
            quote_available=config.initial_quote,
            base_reserve=config.min_base_reserve,
            quote_reserve=config.min_quote_reserve,
            updated_at=datetime.now(UTC),
        )
        self._repo.save(inventory)
        return inventory

    def reserve_for_cycle(
        self,
        pair: str,
        base_qty: Decimal,
        quote_qty: Decimal,
    ) -> None:
        """Reserve inventory for a new cycle (reduce available)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        inventory.base_available -= base_qty
        inventory.quote_available -= quote_qty
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)

    def release_reservation(
        self,
        pair: str,
        base_qty: Decimal,
        quote_qty: Decimal,
    ) -> None:
        """Release reservation when cycle closes (increase available)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        inventory.base_available += base_qty
        inventory.quote_available += quote_qty
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)

    def add_profit_base(self, pair: str, amount: Decimal) -> None:
        """Add base asset profit (from sell-side win)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        inventory.base_total += amount
        inventory.base_available += amount
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)

    def add_profit_quote(self, pair: str, amount: Decimal) -> None:
        """Add quote asset profit (from buy-side win)"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        inventory.quote_total += amount
        inventory.quote_available += amount
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)

    def deduct_loss_base(self, pair: str, amount: Decimal) -> None:
        """Deduct base asset loss"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        inventory.base_total -= amount
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)

    def deduct_loss_quote(self, pair: str, amount: Decimal) -> None:
        """Deduct quote asset loss"""
        inventory = self.get_inventory(pair)
        if inventory is None:
            raise ValueError(f"No inventory for pair {pair}")

        inventory.quote_total -= amount
        inventory.updated_at = datetime.now(UTC)
        self._repo.update(inventory)
