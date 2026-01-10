"""InventoryManager - tracks real and virtual balance.

The inventory model works as follows:
- Real balance: actual assets owned (changes only on executed trades)
- Virtual inventory: what each side "holds" (always sums to real balance)

Initial state:
  Real: 100,000 USDT, 1.0 BTC
  Buy-side virtual: (100,000 USDT, 0 BTC)  <- holds all USDT
  Sell-side virtual: (0 USDT, 1.0 BTC)     <- holds all BTC

When a cycle opens at POC:
  - Buy-side needs base to potentially sell if price rises
    (transfer base from sell-side to buy-side)
  - Sell-side needs quote to potentially spend if price drops
    (transfer quote from buy-side to sell-side)

Trade execution scenarios:

1. Buy-side takes profit (price rose):
   - Execute: sell base, receive quote
   - Real: -base, +quote
   - Buy-side virtual: -base, +quote

2. Sell-side closes as loser (buy-side won, price returning to POC):
   - Execute: buy base, spend quote (buying back the position)
   - Real: +base, -quote
   - Sell-side virtual: +base, -quote
   - Result: inventory returns to pre-cycle state (minus profit captured)

3. Sell-side takes profit (price dropped):
   - Execute: buy base, spend quote
   - Real: +base, -quote
   - Sell-side virtual: +base, -quote

4. Buy-side closes as loser (sell-side won, price returning to POC):
   - Execute: sell base, receive quote (closing the position)
   - Real: -base, +quote
   - Buy-side virtual: -base, +quote
   - Result: inventory returns to pre-cycle state (minus profit captured)
"""

import logging
import uuid
from decimal import Decimal

from dics.domain import Inventory, PositionSide
from dics.ports import InventoryRepository

logger = logging.getLogger(__name__)


class InventoryManager:
    """Tracks real and virtual balance for each pair."""

    def __init__(self, inventory_repository: InventoryRepository, check_invariants: bool = True):
        self.inventory_repo = inventory_repository
        self._check_invariants = check_invariants

    def _assert_invariants(self, inventory: Inventory) -> None:
        """Check inventory invariants if enabled."""
        if self._check_invariants:
            try:
                inventory.check_invariants()
            except AssertionError as e:
                logger.error("Inventory invariant violation: %s", e)
                raise

    def initialize_inventory(
        self,
        pair: str,
        base_asset: str,
        quote_asset: str,
        initial_base: Decimal,
        initial_quote: Decimal,
    ) -> Inventory:
        """Initialize inventory for a pair.

        Initially:
        - Buy-side holds all quote (USDT) and no base
        - Sell-side holds all base (BTC) and no quote
        """
        inventory = Inventory(
            id=str(uuid.uuid4()),
            pair=pair,
            base_asset=base_asset,
            quote_asset=quote_asset,
            base_real=initial_base,
            quote_real=initial_quote,
            # Buy-side starts with all quote, no base
            buy_side_quote_virtual=initial_quote,
            buy_side_base_virtual=Decimal("0"),
            # Sell-side starts with all base, no quote
            sell_side_base_virtual=initial_base,
            sell_side_quote_virtual=Decimal("0"),
        )
        self._assert_invariants(inventory)
        self.inventory_repo.save(inventory)
        return inventory

    def get_inventory(self, pair: str) -> Inventory | None:
        """Get inventory for a pair."""
        return self.inventory_repo.get(pair)

    def get_or_create_inventory(
        self,
        pair: str,
        base_asset: str,
        quote_asset: str,
        initial_base: Decimal = Decimal("0"),
        initial_quote: Decimal = Decimal("0"),
    ) -> Inventory:
        """Get existing inventory or create new one."""
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            inventory = self.initialize_inventory(
                pair, base_asset, quote_asset, initial_base, initial_quote
            )
        return inventory

    def get_real_balance(self, pair: str) -> tuple[Decimal, Decimal]:
        """Get real balance (base, quote) for a pair."""
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            return Decimal("0"), Decimal("0")
        return inventory.base_real, inventory.quote_real

    def get_available_balance(self, pair: str) -> tuple[Decimal, Decimal]:
        """Get available balance for opening new cycles.

        Returns (base available from sell-side, quote available from buy-side).
        """
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            return Decimal("0"), Decimal("0")
        return inventory.available_base, inventory.available_quote

    def reserve_for_cycle(
        self,
        pair: str,
        base_for_buy_side: Decimal,
        quote_for_sell_side: Decimal,
    ) -> None:
        """Reserve inventory when a new cycle opens.

        When a cycle opens at POC:
        - Buy-side needs base to potentially sell if price rises
          (transfer base from sell-side to buy-side)
        - Sell-side needs quote to potentially spend if price drops
          (transfer quote from buy-side to sell-side)
        """
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            raise ValueError(f"No inventory found for pair: {pair}")

        # Transfer base from sell-side to buy-side
        inventory.sell_side_base_virtual -= base_for_buy_side
        inventory.buy_side_base_virtual += base_for_buy_side

        # Transfer quote from buy-side to sell-side
        inventory.buy_side_quote_virtual -= quote_for_sell_side
        inventory.sell_side_quote_virtual += quote_for_sell_side

        self._assert_invariants(inventory)
        self.inventory_repo.update(inventory)

    def release_virtual(
        self,
        pair: str,
        side: PositionSide,
        base_amount: Decimal = Decimal("0"),
        quote_amount: Decimal = Decimal("0"),
    ) -> None:
        """Release virtual reservation when a position closes without trading.

        This reverses the reservation made in reserve_for_cycle.
        Used for stale cycle cleanup when virtual positions are cancelled.
        """
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            raise ValueError(f"No inventory found for pair: {pair}")

        if side == PositionSide.BUY:
            # Return base from buy-side to sell-side
            inventory.buy_side_base_virtual -= base_amount
            inventory.sell_side_base_virtual += base_amount
        else:
            # Return quote from sell-side to buy-side
            inventory.sell_side_quote_virtual -= quote_amount
            inventory.buy_side_quote_virtual += quote_amount

        self._assert_invariants(inventory)
        self.inventory_repo.update(inventory)

    def execute_buy_side_profit(
        self,
        pair: str,
        base_sold: Decimal,
        quote_received: Decimal,
    ) -> None:
        """Handle buy-side taking profit (sold base at profit).

        Buy-side wins! Executes: sell base, receive quote.
        - Real: -base, +quote
        - Buy-side virtual: -base, +quote (converted BTC to USDT)
        - The received quote is PENDING until cycle completes
        """
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            raise ValueError(f"No inventory found for pair: {pair}")

        # Real balance changes
        inventory.base_real -= base_sold
        inventory.quote_real += quote_received

        # Buy-side virtual: sold base, received quote
        inventory.buy_side_base_virtual -= base_sold
        inventory.buy_side_quote_virtual += quote_received

        # Mark the received quote as pending (not available for new cycles)
        inventory.buy_side_pending_quote += quote_received

        self._assert_invariants(inventory)
        self.inventory_repo.update(inventory)

    def execute_sell_side_profit(
        self,
        pair: str,
        quote_spent: Decimal,
        base_received: Decimal,
    ) -> None:
        """Handle sell-side taking profit (bought base at lower price).

        Sell-side wins! Executes: spend quote, receive base.
        - Real: +base, -quote
        - Sell-side virtual: +base, -quote (bought BTC with USDT)
        - The received base is PENDING until cycle completes
        """
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            raise ValueError(f"No inventory found for pair: {pair}")

        # Real balance changes
        inventory.base_real += base_received
        inventory.quote_real -= quote_spent

        # Sell-side virtual: spent quote, received base
        inventory.sell_side_quote_virtual -= quote_spent
        inventory.sell_side_base_virtual += base_received

        # Mark the received base as pending (not available for new cycles)
        inventory.sell_side_pending_base += base_received

        self._assert_invariants(inventory)
        self.inventory_repo.update(inventory)

    def execute_buy_side_close(
        self,
        pair: str,
        base_sold: Decimal,
        quote_received: Decimal,
    ) -> None:
        """Handle buy-side closing as loser (sells base to close position).

        Buy-side lost (price dropped, sell-side won). Now closing at breakeven.
        Executes: sell base, receive quote (closing the reserved position).
        - Real: -base, +quote
        - Buy-side virtual: -base, +quote (sold the reserved BTC)
        """
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            raise ValueError(f"No inventory found for pair: {pair}")

        # Real balance changes
        inventory.base_real -= base_sold
        inventory.quote_real += quote_received

        # Buy-side virtual: sold base, received quote
        inventory.buy_side_base_virtual -= base_sold
        inventory.buy_side_quote_virtual += quote_received

        self._assert_invariants(inventory)
        self.inventory_repo.update(inventory)

    def execute_sell_side_close(
        self,
        pair: str,
        quote_spent: Decimal,
        base_received: Decimal,
    ) -> None:
        """Handle sell-side closing as loser (buys base to close position).

        Sell-side lost (price rose, buy-side won). Now closing at breakeven.
        Executes: spend quote, receive base (buying BTC with reserved USDT).
        - Real: +base, -quote
        - Sell-side virtual: -quote, +base (bought BTC back)
        """
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            raise ValueError(f"No inventory found for pair: {pair}")

        # Real balance changes
        inventory.base_real += base_received
        inventory.quote_real -= quote_spent

        # Sell-side virtual: spent quote, received base
        inventory.sell_side_quote_virtual -= quote_spent
        inventory.sell_side_base_virtual += base_received

        self._assert_invariants(inventory)
        self.inventory_repo.update(inventory)

    def release_pending_on_cycle_complete(
        self,
        pair: str,
        buy_side_won: bool,
        pending_quote: Decimal = Decimal("0"),
        pending_base: Decimal = Decimal("0"),
    ) -> None:
        """Release pending assets when a cycle completes.

        When a cycle completes:
        - If buy-side won: release the pending quote from buy-side profit
        - If sell-side won: release the pending base from sell-side profit
        """
        inventory = self.inventory_repo.get(pair)
        if inventory is None:
            raise ValueError(f"No inventory found for pair: {pair}")

        if buy_side_won and pending_quote > 0:
            inventory.buy_side_pending_quote -= pending_quote
        elif not buy_side_won and pending_base > 0:
            inventory.sell_side_pending_base -= pending_base

        self.inventory_repo.update(inventory)
