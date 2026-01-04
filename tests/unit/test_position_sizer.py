"""Unit tests for PositionSizer"""

from decimal import Decimal
from unittest.mock import Mock

import pytest

from dics.config import StrategyConfig
from dics.core.position_sizer import PositionSizer
from tests.conftest import make_inventory


@pytest.fixture
def inventory_manager():
    return Mock()


@pytest.fixture
def cycle_manager():
    return Mock()


@pytest.fixture
def config():
    return StrategyConfig(max_cycles=10)


@pytest.fixture
def sizer(inventory_manager, cycle_manager, config):
    return PositionSizer(inventory_manager, cycle_manager, config)


class TestCalculateSize:
    def test_divides_available_by_remaining_slots(self, sizer, inventory_manager, cycle_manager):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        inv.base_reserve = Decimal("0")  # No reserve for simple math
        inv.quote_reserve = Decimal("0")
        inventory_manager.get_inventory.return_value = inv
        inventory_manager.get_available_base.return_value = Decimal("1")
        inventory_manager.get_available_quote.return_value = Decimal("100000")
        cycle_manager.get_open_cycle_count.return_value = 0  # No open cycles

        base, quote = sizer.calculate_size("BTCUSDT")

        # 1 BTC / 10 slots = 0.1 BTC per cycle
        assert base == Decimal("0.1")
        assert quote == Decimal("10000")

    def test_accounts_for_open_cycles(self, sizer, inventory_manager, cycle_manager):
        inv = make_inventory(base=Decimal("0.5"), quote=Decimal("50000"))
        inv.base_reserve = Decimal("0")
        inv.quote_reserve = Decimal("0")
        inventory_manager.get_inventory.return_value = inv
        inventory_manager.get_available_base.return_value = Decimal("0.5")
        inventory_manager.get_available_quote.return_value = Decimal("50000")
        cycle_manager.get_open_cycle_count.return_value = 5  # 5 open, 5 remaining

        base, quote = sizer.calculate_size("BTCUSDT")

        # 0.5 BTC / 5 remaining slots = 0.1 BTC
        assert base == Decimal("0.1")
        assert quote == Decimal("10000")

    def test_returns_zero_when_max_cycles_reached(self, sizer, inventory_manager, cycle_manager):
        cycle_manager.get_open_cycle_count.return_value = 10  # All slots used

        base, quote = sizer.calculate_size("BTCUSDT")

        assert base == Decimal("0")
        assert quote == Decimal("0")

    def test_respects_reserve(self, sizer, inventory_manager, cycle_manager):
        inv = make_inventory(base=Decimal("0.2"), quote=Decimal("20000"))
        inv.base_reserve = Decimal("0.1")  # Only 0.1 allocatable
        inv.quote_reserve = Decimal("10000")  # Only 10000 allocatable
        inventory_manager.get_inventory.return_value = inv
        inventory_manager.get_available_base.return_value = Decimal("0.2")
        inventory_manager.get_available_quote.return_value = Decimal("20000")
        cycle_manager.get_open_cycle_count.return_value = 0

        base, quote = sizer.calculate_size("BTCUSDT")

        # (0.2 - 0.1 reserve) / 10 = 0.01
        assert base == Decimal("0.01")
        assert quote == Decimal("1000")


class TestCanOpenCycle:
    def test_true_when_slots_and_inventory_available(self, sizer, inventory_manager, cycle_manager):
        inv = make_inventory(base=Decimal("1"), quote=Decimal("100000"))
        inv.base_reserve = Decimal("0")
        inv.quote_reserve = Decimal("0")
        inventory_manager.get_inventory.return_value = inv
        inventory_manager.get_available_base.return_value = Decimal("1")
        inventory_manager.get_available_quote.return_value = Decimal("100000")
        cycle_manager.get_open_cycle_count.return_value = 5

        assert sizer.can_open_cycle("BTCUSDT") is True

    def test_false_when_max_cycles_reached(self, sizer, cycle_manager):
        cycle_manager.get_open_cycle_count.return_value = 10

        assert sizer.can_open_cycle("BTCUSDT") is False
