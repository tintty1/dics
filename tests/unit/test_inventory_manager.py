"""Unit tests for InventoryManager"""

from datetime import datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest

from dics.config import PairInventoryConfig
from dics.core.inventory_manager import InventoryManager
from tests.conftest import make_inventory


@pytest.fixture
def repo():
    return Mock()


@pytest.fixture
def manager(repo):
    return InventoryManager(repo)


class TestCanOpenCycle:
    def test_true_when_sufficient_inventory(self, manager, repo):
        repo.get.return_value = make_inventory(base=Decimal("1"), quote=Decimal("100000"))

        result = manager.can_open_cycle("BTCUSDT", Decimal("0.1"), Decimal("10000"))

        assert result is True

    def test_false_when_would_breach_reserve(self, manager, repo):
        inv = make_inventory(base=Decimal("0.15"), quote=Decimal("100000"))
        inv.base_reserve = Decimal("0.1")
        repo.get.return_value = inv

        # Trying to allocate 0.1 would leave only 0.05, below reserve of 0.1
        result = manager.can_open_cycle("BTCUSDT", Decimal("0.1"), Decimal("1000"))

        assert result is False


class TestReservation:
    def test_reserve_reduces_available(self, manager, repo):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        repo.get.return_value = inv

        manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("10000"))

        assert inv.base_available == Decimal("0.9")
        assert inv.quote_available == Decimal("90000")
        repo.update.assert_called_once()

    def test_release_increases_available(self, manager, repo):
        inv = make_inventory(base=Decimal("0.9"), quote=Decimal("90000"))
        repo.get.return_value = inv

        manager.release_reservation("BTCUSDT", Decimal("0.1"), Decimal("10000"))

        assert inv.base_available == Decimal("1.0")
        assert inv.quote_available == Decimal("100000")


class TestProfitTracking:
    def test_add_quote_profit_increases_totals(self, manager, repo):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        repo.get.return_value = inv

        manager.add_profit_quote("BTCUSDT", Decimal("500"))

        assert inv.quote_total == Decimal("100500")
        assert inv.quote_available == Decimal("100500")

    def test_add_base_profit_increases_totals(self, manager, repo):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        repo.get.return_value = inv

        manager.add_profit_base("BTCUSDT", Decimal("0.005"))

        assert inv.base_total == Decimal("1.005")
        assert inv.base_available == Decimal("1.005")
