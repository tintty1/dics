"""Unit tests for StrategyEngine"""

from decimal import Decimal
from unittest.mock import Mock

import pytest

from dics.adapters.policies.default import (
    NoAveragingPolicy,
    SpacingCycleOpenPolicy,
    TargetCloseLosingSidePolicy,
)
from dics.config import StrategyConfig
from dics.core.strategy_engine import StrategyEngine
from dics.domain.value_objects import PositionSide, PositionStatus, PriceUpdate
from tests.conftest import make_cycle, make_poc


@pytest.fixture
def cycle_manager():
    return Mock()


@pytest.fixture
def inventory_manager():
    return Mock()


@pytest.fixture
def poc_calculator():
    return Mock()


@pytest.fixture
def position_sizer():
    return Mock()


@pytest.fixture
def exchange():
    return Mock()


@pytest.fixture
def data_feed():
    return Mock()


@pytest.fixture
def clock():
    mock = Mock()
    from datetime import UTC, datetime

    mock.now.return_value = datetime.now(UTC)
    return mock


@pytest.fixture
def notifier():
    return Mock()


@pytest.fixture
def config():
    return StrategyConfig(
        pairs=["BTCUSDT"],
        cycle_spacing_pct=Decimal("5"),
        profit_target_pct=Decimal("5"),
        max_cycles=10,
    )


@pytest.fixture
def cycle_open_policy(config):
    return SpacingCycleOpenPolicy(spacing_pct=config.cycle_spacing_pct)


@pytest.fixture
def averaging_policy():
    return NoAveragingPolicy()


@pytest.fixture
def close_losing_side_policy():
    return TargetCloseLosingSidePolicy(target_pct=Decimal("0"), tolerance_pct=Decimal("0.1"))


@pytest.fixture
def engine(
    cycle_manager,
    inventory_manager,
    poc_calculator,
    position_sizer,
    exchange,
    data_feed,
    clock,
    notifier,
    config,
    cycle_open_policy,
    averaging_policy,
    close_losing_side_policy,
):
    return StrategyEngine(
        cycle_manager=cycle_manager,
        inventory_manager=inventory_manager,
        poc_calculator=poc_calculator,
        position_sizer=position_sizer,
        exchange=exchange,
        data_feed=data_feed,
        clock=clock,
        notifier=notifier,
        config=config,
        cycle_open_policy=cycle_open_policy,
        averaging_policy=averaging_policy,
        close_losing_side_policy=close_losing_side_policy,
    )


class TestShouldOpenCycle:
    def test_first_cycle_always_opens(self, engine: StrategyEngine, cycle_manager, position_sizer):
        cycle_manager.get_last_cycle.return_value = None
        position_sizer.can_open_cycle.return_value = True

        assert engine._should_open_cycle("BTCUSDT", Decimal("100000")) is True

    def test_opens_when_price_moved_enough(self, engine, cycle_manager, position_sizer):
        last_cycle = make_cycle(poc=Decimal("100000"))
        cycle_manager.get_last_cycle.return_value = last_cycle
        position_sizer.can_open_cycle.return_value = True

        # 5% move up
        assert engine._should_open_cycle("BTCUSDT", Decimal("105000")) is True
        # 5% move down
        assert engine._should_open_cycle("BTCUSDT", Decimal("95000")) is True

    def test_no_open_when_price_within_threshold(self, engine, cycle_manager, position_sizer):
        last_cycle = make_cycle(poc=Decimal("100000"))
        cycle_manager.get_last_cycle.return_value = last_cycle
        position_sizer.can_open_cycle.return_value = True

        # Only 2% move
        assert engine._should_open_cycle("BTCUSDT", Decimal("102000")) is False


class TestProfitTargets:
    def test_buy_side_hits_target_when_price_rises(self, engine: StrategyEngine):
        cycle = make_cycle(poc=Decimal("100000"))
        position = cycle.buy_side

        # 5% above entry
        assert engine._hit_profit_target(position, Decimal("105000")) is True
        # 4% above entry
        assert engine._hit_profit_target(position, Decimal("104000")) is False

    def test_sell_side_hits_target_when_price_falls(self, engine):
        cycle = make_cycle(poc=Decimal("100000"))
        position = cycle.sell_side

        # 5% below entry
        assert engine._hit_profit_target(position, Decimal("95000")) is True
        # 4% below entry
        assert engine._hit_profit_target(position, Decimal("96000")) is False


class TestCloseLosingSide:
    def test_should_close_when_price_returns_to_target(self, close_losing_side_policy):
        cycle = make_cycle(poc=Decimal("100000"))
        position = cycle.buy_side
        position.status = PositionStatus.OPEN

        # Policy is configured with target_pct=0 (breakeven), tolerance=0.1%
        # Buy side closes when price rises back to avg_price
        assert close_losing_side_policy.should_close(position, Decimal("100000")) is True
        # Within tolerance (0.1% = 100 on 100k)
        assert close_losing_side_policy.should_close(position, Decimal("99910")) is True
        # Below tolerance - don't close yet
        assert close_losing_side_policy.should_close(position, Decimal("99800")) is False
