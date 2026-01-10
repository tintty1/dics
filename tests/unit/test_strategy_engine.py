"""Unit tests for StrategyEngine."""

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest

from dics.config import Config, PairConfig
from dics.config.models import BacktestConfig
from dics.domain import (
    Cycle,
    CycleStatus,
    Position,
    PositionSide,
    PositionStatus,
    PriceUpdate,
    TradeSide,
)
from dics.core.cycle_manager import CycleManager
from dics.core.inventory_manager import InventoryManager
from dics.core.poc_calculator import POCCalculator
from dics.core.position_sizer import PositionSizer
from dics.core.strategy_engine import StrategyEngine
from dics.adapters.backtest import (
    BacktestClock,
    BacktestExchange,
    InMemoryCycleRepository,
    InMemoryInventoryRepository,
    InMemoryPositionRepository,
)
from dics.adapters.policies import (
    SpacingCycleOpenPolicy,
    NoAveragingPolicy,
    TargetCloseLosingSidePolicy,
)


@pytest.fixture
def config():
    return Config(
        pairs={
            "BTCUSDT": PairConfig(
                pair="BTCUSDT",
                initial_base=Decimal("1.0"),
                initial_quote=Decimal("100000"),
                profit_target_pct=Decimal("5.0"),
                min_cycle_spacing_pct=Decimal("3.0"),
                close_target_pct=Decimal("0.0"),
                max_cycle_age_days=30,
            )
        },
        max_open_cycles_per_pair=10,
        backtest=BacktestConfig(data_dir=Path("data"), fee_rate=Decimal("0.001")),
    )


@pytest.fixture
def clock():
    return BacktestClock()


@pytest.fixture
def exchange(config, clock):
    ex = BacktestExchange(config, clock)
    ex.set_balance("BTC", Decimal("1.0"))
    ex.set_balance("USDT", Decimal("100000"))
    ex.set_price("BTCUSDT", Decimal("50000"))
    return ex


@pytest.fixture
def cycle_manager():
    return CycleManager(InMemoryCycleRepository(), InMemoryPositionRepository())


@pytest.fixture
def inventory_manager():
    repo = InMemoryInventoryRepository()
    mgr = InventoryManager(repo)
    mgr.initialize_inventory("BTCUSDT", "BTC", "USDT", Decimal("1.0"), Decimal("100000"))
    return mgr


@pytest.fixture
def position_sizer(config, inventory_manager, cycle_manager):
    return PositionSizer(config, inventory_manager, cycle_manager)


@pytest.fixture
def engine(config, exchange, cycle_manager, inventory_manager, position_sizer, clock):
    # Mock POC calculator to return current price
    poc_calc = Mock(spec=POCCalculator)
    poc_calc.get_cached_poc.return_value = None

    # Mock data feed
    data_feed = Mock()

    # Mock notifier
    notifier = Mock()

    return StrategyEngine(
        config=config,
        exchange=exchange,
        data_feed=data_feed,
        cycle_manager=cycle_manager,
        inventory_manager=inventory_manager,
        poc_calculator=poc_calc,
        position_sizer=position_sizer,
        cycle_open_policy=SpacingCycleOpenPolicy(config),
        averaging_policy=NoAveragingPolicy(config),
        close_losing_side_policy=TargetCloseLosingSidePolicy(config),
        notifier=notifier,
        clock=clock,
    )


def make_update(price: Decimal, ts: datetime | None = None) -> PriceUpdate:
    ts = ts or datetime.now()
    return PriceUpdate(
        pair="BTCUSDT",
        price=price,
        open=price,
        high=price,
        low=price,
        close=price,
        volume=Decimal("100"),
        open_timestamp=ts,
        timestamp=ts,
    )


class TestCheckProfitTargets:
    """Tests for profit target checking."""

    def test_buy_side_profits_when_price_rises_5_percent(
        self, engine, exchange, cycle_manager, inventory_manager
    ):
        # Create cycle at POC 50000
        cycle = cycle_manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        inventory_manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("5000"))

        # Price rises to 52500 (5% up)
        exchange.set_price("BTCUSDT", Decimal("52500"))
        engine._on_price_update("BTCUSDT", make_update(Decimal("52500")))

        # Buy side should have taken profit
        assert cycle.buy_side.status == PositionStatus.PROFIT_TAKEN
        assert len(cycle.buy_side.trades) == 1
        assert cycle.buy_side.trades[0].side == TradeSide.SELL

    def test_sell_side_profits_when_price_drops_5_percent(
        self, engine, exchange, cycle_manager, inventory_manager
    ):
        # Create cycle at POC 50000
        cycle = cycle_manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        inventory_manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("5000"))

        # Price drops to 47500 (5% down)
        exchange.set_price("BTCUSDT", Decimal("47500"))
        engine._on_price_update("BTCUSDT", make_update(Decimal("47500")))

        # Sell side should have taken profit
        assert cycle.sell_side.status == PositionStatus.PROFIT_TAKEN
        assert len(cycle.sell_side.trades) == 1
        assert cycle.sell_side.trades[0].side == TradeSide.BUY

    def test_other_side_marked_open_when_one_profits(
        self, engine, exchange, cycle_manager, inventory_manager
    ):
        cycle = cycle_manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        inventory_manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("5000"))

        # Buy side takes profit
        exchange.set_price("BTCUSDT", Decimal("52500"))
        engine._on_price_update("BTCUSDT", make_update(Decimal("52500")))

        # Sell side should be marked OPEN (loser)
        assert cycle.sell_side.status == PositionStatus.OPEN


class TestCloseLosingSide:
    """Tests for closing losing positions."""

    def test_losing_side_closes_at_breakeven(
        self, engine, exchange, cycle_manager, inventory_manager
    ):
        cycle = cycle_manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        inventory_manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("5000"))

        # Buy side profits at 52500
        exchange.set_price("BTCUSDT", Decimal("52500"))
        engine._on_price_update("BTCUSDT", make_update(Decimal("52500")))

        # Sell side is now OPEN, price returns to POC (breakeven)
        exchange.set_price("BTCUSDT", Decimal("50000"))
        engine._on_price_update("BTCUSDT", make_update(Decimal("50000")))

        # Sell side should be closed
        assert cycle.sell_side.status == PositionStatus.CLOSED
        assert cycle.status == CycleStatus.COMPLETED


class TestCycleOpening:
    """Tests for cycle opening logic."""

    def test_opens_cycle_when_conditions_met(self, engine, exchange, cycle_manager):
        exchange.set_price("BTCUSDT", Decimal("50000"))

        # First update should open a cycle
        engine._on_price_update("BTCUSDT", make_update(Decimal("50000")))

        open_cycles = cycle_manager.get_open_cycles("BTCUSDT")
        assert len(open_cycles) == 1

    def test_respects_max_cycles_limit(
        self, engine, exchange, cycle_manager, inventory_manager, config
    ):
        exchange.set_price("BTCUSDT", Decimal("50000"))

        # Manually create 10 cycles (max)
        for i in range(10):
            poc = Decimal("50000") + i * Decimal("2000")  # Space them out
            cycle_manager.create_cycle(
                "BTCUSDT", poc, Decimal("0.1"), Decimal("0.1"), datetime.now()
            )
            inventory_manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("5000"))

        initial_count = len(cycle_manager.get_open_cycles("BTCUSDT"))

        # Try to trigger new cycle
        engine._on_price_update("BTCUSDT", make_update(Decimal("80000")))

        # Should not open new cycle
        assert len(cycle_manager.get_open_cycles("BTCUSDT")) == initial_count


class TestReleasePending:
    """Tests for pending asset release on cycle completion."""

    def test_releases_pending_quote_when_buy_side_wins(
        self, engine, exchange, cycle_manager, inventory_manager
    ):
        cycle = cycle_manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        inventory_manager.reserve_for_cycle("BTCUSDT", Decimal("0.1"), Decimal("5000"))

        inventory = inventory_manager.get_inventory("BTCUSDT")
        initial_pending = inventory.buy_side_pending_quote

        # Buy side profits
        exchange.set_price("BTCUSDT", Decimal("52500"))
        engine._on_price_update("BTCUSDT", make_update(Decimal("52500")))

        # Pending should increase after profit
        inventory = inventory_manager.get_inventory("BTCUSDT")
        assert inventory.buy_side_pending_quote > initial_pending

        # Sell side closes at breakeven
        exchange.set_price("BTCUSDT", Decimal("50000"))
        engine._on_price_update("BTCUSDT", make_update(Decimal("50000")))

        # Pending should be released
        inventory = inventory_manager.get_inventory("BTCUSDT")
        assert inventory.buy_side_pending_quote == Decimal("0")
