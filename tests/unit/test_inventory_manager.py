"""Unit tests for InventoryManager.

Tests the inventory accounting model where:
- Virtual inventories represent what each side "holds"
- Buy-side starts with all quote (USDT), no base (BTC)
- Sell-side starts with all base (BTC), no quote (USDT)
- Virtual inventories always sum to real balance (invariant)
"""

import pytest
from decimal import Decimal

from dics.domain import Inventory, PositionSide
from dics.core.inventory_manager import InventoryManager
from dics.adapters.backtest import InMemoryInventoryRepository


@pytest.fixture
def inventory_repo():
    """Create a fresh in-memory inventory repository."""
    return InMemoryInventoryRepository()


@pytest.fixture
def inventory_manager(inventory_repo):
    """Create an InventoryManager with in-memory repository."""
    return InventoryManager(inventory_repo, check_invariants=True)


class TestInventoryInitialization:
    """Tests for inventory initialization."""

    def test_initialize_inventory_sets_correct_virtual_balances(self, inventory_manager):
        """Initially, buy-side gets all quote and sell-side gets all base."""
        inventory = inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Real balance should match initial
        assert inventory.base_real == Decimal("1.0")
        assert inventory.quote_real == Decimal("50000")

        # Buy-side: all quote, no base
        assert inventory.buy_side_quote_virtual == Decimal("50000")
        assert inventory.buy_side_base_virtual == Decimal("0")

        # Sell-side: all base, no quote
        assert inventory.sell_side_base_virtual == Decimal("1.0")
        assert inventory.sell_side_quote_virtual == Decimal("0")

    def test_invariant_holds_after_initialization(self, inventory_manager):
        """Virtual sums should equal real after initialization."""
        inventory = inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("0.5"),
            initial_quote=Decimal("25000"),
        )

        assert inventory.total_base_virtual == inventory.base_real
        assert inventory.total_quote_virtual == inventory.quote_real

    def test_available_balance_matches_virtual(self, inventory_manager):
        """Available base comes from sell-side, available quote from buy-side."""
        inventory = inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("2.0"),
            initial_quote=Decimal("100000"),
        )

        # Available base = sell_side_base_virtual
        assert inventory.available_base == Decimal("2.0")
        # Available quote = buy_side_quote_virtual
        assert inventory.available_quote == Decimal("100000")


class TestReserveForCycle:
    """Tests for reserve_for_cycle - reserving inventory when opening a cycle."""

    def test_reserve_transfers_between_sides(self, inventory_manager):
        """Reserving should transfer base to buy-side and quote to sell-side."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Reserve for a cycle: 0.1 BTC for buy-side, 5000 USDT for sell-side
        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Real balance unchanged
        assert inventory.base_real == Decimal("1.0")
        assert inventory.quote_real == Decimal("50000")

        # Buy-side received base, gave up quote
        assert inventory.buy_side_base_virtual == Decimal("0.1")
        assert inventory.buy_side_quote_virtual == Decimal("45000")

        # Sell-side gave up base, received quote
        assert inventory.sell_side_base_virtual == Decimal("0.9")
        assert inventory.sell_side_quote_virtual == Decimal("5000")

    def test_invariant_holds_after_reserve(self, inventory_manager):
        """Virtual sums should equal real after reserving."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")
        assert inventory.total_base_virtual == inventory.base_real
        assert inventory.total_quote_virtual == inventory.quote_real

    def test_available_balance_decreases_after_reserve(self, inventory_manager):
        """Available balance should decrease as inventory is reserved."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        base_avail, quote_avail = inventory_manager.get_available_balance("BTCUSDT")
        assert base_avail == Decimal("1.0")
        assert quote_avail == Decimal("50000")

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        base_avail, quote_avail = inventory_manager.get_available_balance("BTCUSDT")
        # Available base (from sell-side) decreased
        assert base_avail == Decimal("0.9")
        # Available quote (from buy-side) decreased
        assert quote_avail == Decimal("45000")


class TestBuySideProfit:
    """Tests for execute_buy_side_profit - buy-side sells base at profit."""

    def test_buy_side_profit_updates_real_and_virtual(self, inventory_manager):
        """Buy-side profit: sell base, receive quote."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Reserve for cycle
        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Buy-side takes profit: sell 0.1 BTC at profit, receive 5500 USDT
        inventory_manager.execute_buy_side_profit(
            pair="BTCUSDT",
            base_sold=Decimal("0.1"),
            quote_received=Decimal("5500"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Real balance changed
        assert inventory.base_real == Decimal("0.9")  # sold 0.1
        assert inventory.quote_real == Decimal("55500")  # received 5500

        # Buy-side virtual: sold base, received quote
        assert inventory.buy_side_base_virtual == Decimal("0")  # sold the 0.1
        assert inventory.buy_side_quote_virtual == Decimal("50500")  # 45000 + 5500

    def test_invariant_holds_after_buy_side_profit(self, inventory_manager):
        """Virtual sums should equal real after buy-side profit."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        inventory_manager.execute_buy_side_profit(
            pair="BTCUSDT",
            base_sold=Decimal("0.1"),
            quote_received=Decimal("5500"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")
        assert inventory.total_base_virtual == inventory.base_real
        assert inventory.total_quote_virtual == inventory.quote_real


class TestSellSideProfit:
    """Tests for execute_sell_side_profit - sell-side buys base at profit."""

    def test_sell_side_profit_updates_real_and_virtual(self, inventory_manager):
        """Sell-side profit: spend quote, receive base."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Reserve for cycle
        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Sell-side takes profit: spend 4500 USDT (price dropped), receive 0.1 BTC
        inventory_manager.execute_sell_side_profit(
            pair="BTCUSDT",
            quote_spent=Decimal("4500"),
            base_received=Decimal("0.1"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Real balance changed
        assert inventory.base_real == Decimal("1.1")  # received 0.1
        assert inventory.quote_real == Decimal("45500")  # spent 4500

        # Sell-side virtual: spent quote, received base
        assert inventory.sell_side_quote_virtual == Decimal("500")  # 5000 - 4500
        assert inventory.sell_side_base_virtual == Decimal("1.0")  # 0.9 + 0.1

    def test_invariant_holds_after_sell_side_profit(self, inventory_manager):
        """Virtual sums should equal real after sell-side profit."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        inventory_manager.execute_sell_side_profit(
            pair="BTCUSDT",
            quote_spent=Decimal("4500"),
            base_received=Decimal("0.1"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")
        assert inventory.total_base_virtual == inventory.base_real
        assert inventory.total_quote_virtual == inventory.quote_real


class TestBuySideClose:
    """Tests for execute_buy_side_close - buy-side closes as loser."""

    def test_buy_side_close_updates_real_and_virtual(self, inventory_manager):
        """Buy-side close (loser): sell base at breakeven."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Reserve for cycle
        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Sell-side wins first, then buy-side closes at breakeven
        # Buy-side close: sell 0.1 BTC at POC (breakeven), receive 5000 USDT
        inventory_manager.execute_buy_side_close(
            pair="BTCUSDT",
            base_sold=Decimal("0.1"),
            quote_received=Decimal("5000"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Real balance changed
        assert inventory.base_real == Decimal("0.9")  # sold 0.1
        assert inventory.quote_real == Decimal("55000")  # received 5000

        # Buy-side virtual: sold base, received quote
        assert inventory.buy_side_base_virtual == Decimal("0")  # sold the 0.1
        assert inventory.buy_side_quote_virtual == Decimal("50000")  # 45000 + 5000


class TestSellSideClose:
    """Tests for execute_sell_side_close - sell-side closes as loser."""

    def test_sell_side_close_updates_real_and_virtual(self, inventory_manager):
        """Sell-side close (loser): buy base at breakeven."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Reserve for cycle
        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Buy-side wins first, then sell-side closes at breakeven
        # Sell-side close: spend 5000 USDT at POC (breakeven), receive 0.1 BTC
        inventory_manager.execute_sell_side_close(
            pair="BTCUSDT",
            quote_spent=Decimal("5000"),
            base_received=Decimal("0.1"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Real balance changed
        assert inventory.base_real == Decimal("1.1")  # received 0.1
        assert inventory.quote_real == Decimal("45000")  # spent 5000

        # Sell-side virtual: spent quote, received base
        assert inventory.sell_side_quote_virtual == Decimal("0")  # spent the 5000
        assert inventory.sell_side_base_virtual == Decimal("1.0")  # 0.9 + 0.1


class TestReleaseVirtual:
    """Tests for release_virtual - releasing virtual reservations."""

    def test_release_buy_side_returns_base_to_sell_side(self, inventory_manager):
        """Releasing buy-side reservation returns base to sell-side."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Release buy-side reservation (e.g., stale cycle cleanup)
        inventory_manager.release_virtual(
            pair="BTCUSDT",
            side=PositionSide.BUY,
            base_amount=Decimal("0.1"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Buy-side returned base to sell-side
        assert inventory.buy_side_base_virtual == Decimal("0")
        assert inventory.sell_side_base_virtual == Decimal("1.0")

    def test_release_sell_side_returns_quote_to_buy_side(self, inventory_manager):
        """Releasing sell-side reservation returns quote to buy-side."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Release sell-side reservation
        inventory_manager.release_virtual(
            pair="BTCUSDT",
            side=PositionSide.SELL,
            quote_amount=Decimal("5000"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Sell-side returned quote to buy-side
        assert inventory.sell_side_quote_virtual == Decimal("0")
        assert inventory.buy_side_quote_virtual == Decimal("50000")


class TestCompleteCycleScenario:
    """Tests for complete cycle scenarios - from open to close."""

    def test_buy_side_wins_cycle_preserves_base(self, inventory_manager):
        """When buy-side wins, base is preserved (sold then bought back)."""
        # Initial state: 1 BTC, 50000 USDT
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Open cycle at POC = 50000
        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Price goes up to 52500 (5% profit)
        # Buy-side sells 0.1 BTC at 52500, receives 5250 USDT (minus fee ~5)
        inventory_manager.execute_buy_side_profit(
            pair="BTCUSDT",
            base_sold=Decimal("0.1"),
            quote_received=Decimal("5245"),  # 5250 - 5 fee
        )

        # Price returns to POC ~50000
        # Sell-side buys back 0.1 BTC at 50000, spends 5005 USDT (plus fee ~5)
        inventory_manager.execute_sell_side_close(
            pair="BTCUSDT",
            quote_spent=Decimal("5005"),  # 5000 + 5 fee
            base_received=Decimal("0.1"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Base preserved (sold then bought back)
        assert inventory.base_real == Decimal("1.0")
        # Quote increased by profit (~245) minus fees (~10)
        expected_profit = Decimal("5245") - Decimal("5005")  # ~240
        assert inventory.quote_real == Decimal("50000") + expected_profit

        # Invariant holds
        assert inventory.total_base_virtual == inventory.base_real
        assert inventory.total_quote_virtual == inventory.quote_real

    def test_sell_side_wins_cycle_preserves_quote(self, inventory_manager):
        """When sell-side wins, quote is preserved (spent then recovered)."""
        # Initial state: 1 BTC, 50000 USDT
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Open cycle at POC = 50000
        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Price drops to 47500 (5% down)
        # Sell-side buys 0.1 BTC at 47500, spends 4755 USDT (plus fee ~5)
        inventory_manager.execute_sell_side_profit(
            pair="BTCUSDT",
            quote_spent=Decimal("4755"),  # 4750 + 5 fee
            base_received=Decimal("0.1"),
        )

        # Price returns to POC ~50000
        # Buy-side sells 0.1 BTC at 50000, receives 4995 USDT (minus fee ~5)
        inventory_manager.execute_buy_side_close(
            pair="BTCUSDT",
            base_sold=Decimal("0.1"),
            quote_received=Decimal("4995"),  # 5000 - 5 fee
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Quote approximately preserved (spent then recovered, with profit)
        # Profit = 4995 - 4755 = 240 USDT
        expected_quote = Decimal("50000") + (Decimal("4995") - Decimal("4755"))
        assert inventory.quote_real == expected_quote

        # Base approximately preserved (bought then sold)
        assert inventory.base_real == Decimal("1.0")

        # Invariant holds
        assert inventory.total_base_virtual == inventory.base_real
        assert inventory.total_quote_virtual == inventory.quote_real


class TestInvariantViolation:
    """Tests for invariant violation detection."""

    def test_check_invariants_passes_for_valid_state(self, inventory_manager):
        """check_invariants should not raise for valid state."""
        inventory = inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Should not raise
        inventory.check_invariants()

    def test_check_invariants_raises_for_base_mismatch(self):
        """check_invariants should raise if base virtual sum != base real."""
        inventory = Inventory(
            id="test",
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            base_real=Decimal("1.0"),
            quote_real=Decimal("50000"),
            buy_side_base_virtual=Decimal("0.5"),
            buy_side_quote_virtual=Decimal("25000"),
            sell_side_base_virtual=Decimal("0.4"),  # Should be 0.5
            sell_side_quote_virtual=Decimal("25000"),
        )

        with pytest.raises(AssertionError, match="Base invariant violated"):
            inventory.check_invariants()

    def test_check_invariants_raises_for_quote_mismatch(self):
        """check_invariants should raise if quote virtual sum != quote real."""
        inventory = Inventory(
            id="test",
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            base_real=Decimal("1.0"),
            quote_real=Decimal("50000"),
            buy_side_base_virtual=Decimal("0.5"),
            buy_side_quote_virtual=Decimal("25000"),
            sell_side_base_virtual=Decimal("0.5"),
            sell_side_quote_virtual=Decimal("24000"),  # Should be 25000
        )

        with pytest.raises(AssertionError, match="Quote invariant violated"):
            inventory.check_invariants()


class TestAvailableBalance:
    """Tests for available balance calculations."""

    def test_available_base_returns_zero_when_pending_exceeds_virtual(self):
        """available_base should return 0 if pending exceeds virtual."""
        inventory = Inventory(
            id="test",
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            base_real=Decimal("1.0"),
            quote_real=Decimal("50000"),
            buy_side_base_virtual=Decimal("0"),
            buy_side_quote_virtual=Decimal("50000"),
            sell_side_base_virtual=Decimal("1.0"),
            sell_side_quote_virtual=Decimal("0"),
            sell_side_pending_base=Decimal("1.5"),  # More than available
        )

        assert inventory.available_base == Decimal("0")

    def test_available_quote_returns_zero_when_pending_exceeds_virtual(self):
        """available_quote should return 0 if pending exceeds virtual."""
        inventory = Inventory(
            id="test",
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            base_real=Decimal("1.0"),
            quote_real=Decimal("50000"),
            buy_side_base_virtual=Decimal("0"),
            buy_side_quote_virtual=Decimal("50000"),
            sell_side_base_virtual=Decimal("1.0"),
            sell_side_quote_virtual=Decimal("0"),
            buy_side_pending_quote=Decimal("60000"),  # More than available
        )

        assert inventory.available_quote == Decimal("0")

    def test_has_sufficient_balance_true_when_all_positive(self):
        """has_sufficient_balance returns True when all conditions met."""
        inventory = Inventory(
            id="test",
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            base_real=Decimal("1.0"),
            quote_real=Decimal("50000"),
            buy_side_base_virtual=Decimal("0"),
            buy_side_quote_virtual=Decimal("50000"),
            sell_side_base_virtual=Decimal("1.0"),
            sell_side_quote_virtual=Decimal("0"),
        )

        assert inventory.has_sufficient_balance(Decimal("0.1"), Decimal("5000"))

    def test_has_sufficient_balance_false_when_base_real_zero(self):
        """has_sufficient_balance returns False when base_real is zero."""
        inventory = Inventory(
            id="test",
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            base_real=Decimal("0"),  # Zero!
            quote_real=Decimal("50000"),
            buy_side_base_virtual=Decimal("0"),
            buy_side_quote_virtual=Decimal("50000"),
            sell_side_base_virtual=Decimal("0"),
            sell_side_quote_virtual=Decimal("0"),
        )

        assert not inventory.has_sufficient_balance(Decimal("0.1"), Decimal("5000"))

    def test_has_sufficient_balance_false_when_quote_real_zero(self):
        """has_sufficient_balance returns False when quote_real is zero."""
        inventory = Inventory(
            id="test",
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            base_real=Decimal("1.0"),
            quote_real=Decimal("0"),  # Zero!
            buy_side_base_virtual=Decimal("0"),
            buy_side_quote_virtual=Decimal("0"),
            sell_side_base_virtual=Decimal("1.0"),
            sell_side_quote_virtual=Decimal("0"),
        )

        assert not inventory.has_sufficient_balance(Decimal("0.1"), Decimal("5000"))

    def test_has_sufficient_balance_false_when_insufficient_available(self):
        """has_sufficient_balance returns False when available is insufficient."""
        inventory = Inventory(
            id="test",
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            base_real=Decimal("1.0"),
            quote_real=Decimal("50000"),
            buy_side_base_virtual=Decimal("0"),
            buy_side_quote_virtual=Decimal("50000"),
            sell_side_base_virtual=Decimal("1.0"),
            sell_side_quote_virtual=Decimal("0"),
        )

        # Request more than available
        assert not inventory.has_sufficient_balance(Decimal("2.0"), Decimal("5000"))


class TestPendingTracking:
    """Tests for pending asset tracking during incomplete cycles."""

    def test_buy_side_profit_marks_quote_as_pending(self, inventory_manager):
        """When buy-side takes profit, received quote is marked pending."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Buy-side takes profit
        inventory_manager.execute_buy_side_profit(
            pair="BTCUSDT",
            base_sold=Decimal("0.1"),
            quote_received=Decimal("5500"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Quote received is pending
        assert inventory.buy_side_pending_quote == Decimal("5500")

        # Available quote excludes pending
        assert inventory.available_quote == inventory.buy_side_quote_virtual - Decimal("5500")

    def test_sell_side_profit_marks_base_as_pending(self, inventory_manager):
        """When sell-side takes profit, received base is marked pending."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Sell-side takes profit
        inventory_manager.execute_sell_side_profit(
            pair="BTCUSDT",
            quote_spent=Decimal("4500"),
            base_received=Decimal("0.1"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Base received is pending
        assert inventory.sell_side_pending_base == Decimal("0.1")

        # Available base excludes pending
        assert inventory.available_base == inventory.sell_side_base_virtual - Decimal("0.1")

    def test_release_pending_on_cycle_complete_buy_side_wins(self, inventory_manager):
        """Releasing pending quote when buy-side wins makes it available."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Buy-side takes profit
        inventory_manager.execute_buy_side_profit(
            pair="BTCUSDT",
            base_sold=Decimal("0.1"),
            quote_received=Decimal("5500"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")
        available_before = inventory.available_quote

        # Cycle completes - release pending
        inventory_manager.release_pending_on_cycle_complete(
            pair="BTCUSDT",
            buy_side_won=True,
            pending_quote=Decimal("5500"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Pending is now zero
        assert inventory.buy_side_pending_quote == Decimal("0")

        # Available increased by released amount
        assert inventory.available_quote == available_before + Decimal("5500")

    def test_release_pending_on_cycle_complete_sell_side_wins(self, inventory_manager):
        """Releasing pending base when sell-side wins makes it available."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        inventory_manager.reserve_for_cycle(
            pair="BTCUSDT",
            base_for_buy_side=Decimal("0.1"),
            quote_for_sell_side=Decimal("5000"),
        )

        # Sell-side takes profit
        inventory_manager.execute_sell_side_profit(
            pair="BTCUSDT",
            quote_spent=Decimal("4500"),
            base_received=Decimal("0.1"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")
        available_before = inventory.available_base

        # Cycle completes - release pending
        inventory_manager.release_pending_on_cycle_complete(
            pair="BTCUSDT",
            buy_side_won=False,
            pending_base=Decimal("0.1"),
        )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Pending is now zero
        assert inventory.sell_side_pending_base == Decimal("0")

        # Available increased by released amount
        assert inventory.available_base == available_before + Decimal("0.1")

    def test_pending_accumulates_across_multiple_cycles(self, inventory_manager):
        """Pending can accumulate from multiple incomplete cycles."""
        inventory_manager.initialize_inventory(
            pair="BTCUSDT",
            base_asset="BTC",
            quote_asset="USDT",
            initial_base=Decimal("1.0"),
            initial_quote=Decimal("50000"),
        )

        # Open and profit from two cycles
        for i in range(2):
            inventory_manager.reserve_for_cycle(
                pair="BTCUSDT",
                base_for_buy_side=Decimal("0.1"),
                quote_for_sell_side=Decimal("5000"),
            )
            inventory_manager.execute_buy_side_profit(
                pair="BTCUSDT",
                base_sold=Decimal("0.1"),
                quote_received=Decimal("5500"),
            )

        inventory = inventory_manager.get_inventory("BTCUSDT")

        # Both profits are pending
        assert inventory.buy_side_pending_quote == Decimal("11000")  # 5500 * 2
