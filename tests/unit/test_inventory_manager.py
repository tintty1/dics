"""Unit tests for InventoryManager"""

from decimal import Decimal
from unittest.mock import Mock

import pytest

from dics.core.inventory_manager import InventoryManager
from tests.conftest import make_inventory


@pytest.fixture
def repo():
    return Mock()


@pytest.fixture
def cycle_manager():
    """Mock cycle manager that returns zero reservations by default"""
    cm = Mock()
    cm.get_total_reserved.return_value = (Decimal("0"), Decimal("0"))
    return cm


@pytest.fixture
def manager(repo, cycle_manager):
    mgr = InventoryManager(repo, cycle_manager)
    return mgr


class TestGetAvailable:
    def test_returns_total_when_no_reservations(self, manager, repo, cycle_manager):
        repo.get.return_value = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        cycle_manager.get_total_reserved.return_value = (Decimal("0"), Decimal("0"))

        base_avail, quote_avail = manager.get_available("BTCUSDT")

        assert base_avail == Decimal("1")
        assert quote_avail == Decimal("100000")

    def test_subtracts_reservations_from_total(self, manager, repo, cycle_manager):
        repo.get.return_value = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        cycle_manager.get_total_reserved.return_value = (Decimal("0.3"), Decimal("30000"))

        base_avail, quote_avail = manager.get_available("BTCUSDT")

        assert base_avail == Decimal("0.7")
        assert quote_avail == Decimal("70000")


class TestCanOpenCycle:
    def test_true_when_sufficient_inventory(self, manager, repo, cycle_manager):
        repo.get.return_value = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        cycle_manager.get_total_reserved.return_value = (Decimal("0"), Decimal("0"))

        result = manager.can_open_cycle("BTCUSDT", Decimal("0.1"), Decimal("10000"))

        assert result is True

    def test_false_when_would_breach_reserve(self, manager, repo, cycle_manager):
        inv = make_inventory(base=Decimal("0.15"), quote=Decimal("100000"))
        inv.base_reserve = Decimal("0.1")
        repo.get.return_value = inv
        cycle_manager.get_total_reserved.return_value = (Decimal("0"), Decimal("0"))

        # Trying to allocate 0.1 would leave only 0.05, below reserve of 0.1
        result = manager.can_open_cycle("BTCUSDT", Decimal("0.1"), Decimal("1000"))

        assert result is False

    def test_false_when_not_enough_available_due_to_reservations(
        self, manager, repo, cycle_manager
    ):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        repo.get.return_value = inv
        # Already have reservations that consume most of the inventory
        cycle_manager.get_total_reserved.return_value = (Decimal("0.95"), Decimal("95000"))

        result = manager.can_open_cycle("BTCUSDT", Decimal("0.1"), Decimal("10000"))

        assert result is False


class TestBalanceOperations:
    def test_add_quote_increases_total(self, manager, repo):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        repo.get.return_value = inv

        manager.add_quote("BTCUSDT", Decimal("500"))

        assert inv.quote_total == Decimal("100500")
        repo.update.assert_called_once()

    def test_add_base_increases_total(self, manager, repo):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        repo.get.return_value = inv

        manager.add_base("BTCUSDT", Decimal("0.005"))

        assert inv.base_total == Decimal("1.005")

    def test_deduct_quote_decreases_total(self, manager, repo):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        repo.get.return_value = inv

        manager.deduct_quote("BTCUSDT", Decimal("500"))

        assert inv.quote_total == Decimal("99500")

    def test_deduct_base_decreases_total(self, manager, repo):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        repo.get.return_value = inv

        manager.deduct_base("BTCUSDT", Decimal("0.1"))

        assert inv.base_total == Decimal("0.9")
