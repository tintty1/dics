"""Unit tests for PositionSizer."""

from datetime import datetime
from decimal import Decimal

import pytest

from dics.config import Config, PairConfig
from dics.core.cycle_manager import CycleManager
from dics.core.inventory_manager import InventoryManager
from dics.core.position_sizer import PositionSizer
from dics.adapters.backtest import (
    InMemoryCycleRepository,
    InMemoryInventoryRepository,
    InMemoryPositionRepository,
)


@pytest.fixture
def config():
    return Config(
        pairs={
            "BTCUSDT": PairConfig(
                pair="BTCUSDT",
                initial_base=Decimal("1.0"),
                initial_quote=Decimal("100000"),
            )
        },
        max_open_cycles_per_pair=10,
    )


@pytest.fixture
def inventory_manager():
    repo = InMemoryInventoryRepository()
    return InventoryManager(repo)


@pytest.fixture
def cycle_manager():
    return CycleManager(InMemoryCycleRepository(), InMemoryPositionRepository())


@pytest.fixture
def sizer(config, inventory_manager, cycle_manager):
    inventory_manager.initialize_inventory(
        pair="BTCUSDT",
        base_asset="BTC",
        quote_asset="USDT",
        initial_base=Decimal("1.0"),
        initial_quote=Decimal("100000"),
    )
    return PositionSizer(config, inventory_manager, cycle_manager)


class TestCalculateSize:
    """Tests for calculate_size."""

    def test_divides_by_remaining_slots(self, sizer):
        # No open cycles, 10 slots remaining
        base, quote = sizer.calculate_size("BTCUSDT")

        assert base == Decimal("0.1")  # 1.0 / 10
        assert quote == Decimal("10000")  # 100000 / 10

    def test_adjusts_for_open_cycles(self, sizer, cycle_manager, inventory_manager):
        # Open 2 cycles
        for _ in range(2):
            cycle_manager.create_cycle(
                "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
            )
            inventory_manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("10000"))

        # 8 slots remaining, 0.8 BTC and 80000 USDT available
        base, quote = sizer.calculate_size("BTCUSDT")

        assert base == Decimal("0.1")  # 0.8 / 8
        assert quote == Decimal("10000")  # 80000 / 8

    def test_returns_zero_when_no_slots(self, sizer, cycle_manager, inventory_manager):
        # Fill all 10 slots
        for _ in range(10):
            cycle_manager.create_cycle(
                "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
            )
            inventory_manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("10000"))

        base, quote = sizer.calculate_size("BTCUSDT")

        assert base == Decimal("0")
        assert quote == Decimal("0")


class TestCanOpenCycle:
    """Tests for can_open_cycle."""

    def test_returns_true_when_slots_and_inventory_available(self, sizer):
        assert sizer.can_open_cycle("BTCUSDT") is True

    def test_returns_false_when_max_cycles_reached(self, sizer, cycle_manager, inventory_manager):
        for _ in range(10):
            cycle_manager.create_cycle(
                "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
            )
            inventory_manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("10000"))

        assert sizer.can_open_cycle("BTCUSDT") is False

    def test_returns_false_when_no_inventory(self, config, cycle_manager):
        # Create inventory with zero balance
        inv_repo = InMemoryInventoryRepository()
        inv_manager = InventoryManager(inv_repo)
        inv_manager.initialize_inventory("BTCUSDT", "BTC", "USDT", Decimal("0"), Decimal("0"))

        sizer = PositionSizer(config, inv_manager, cycle_manager)

        assert sizer.can_open_cycle("BTCUSDT") is False


class TestGetRemainingSlots:
    """Tests for get_remaining_slots."""

    def test_returns_max_when_no_open_cycles(self, sizer):
        assert sizer.get_remaining_slots("BTCUSDT") == 10

    def test_returns_correct_count(self, sizer, cycle_manager):
        for _ in range(3):
            cycle_manager.create_cycle(
                "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
            )

        assert sizer.get_remaining_slots("BTCUSDT") == 7

    def test_returns_zero_when_full(self, sizer, cycle_manager):
        for _ in range(10):
            cycle_manager.create_cycle(
                "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
            )

        assert sizer.get_remaining_slots("BTCUSDT") == 0
