"""Unit tests for policy classes"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from dics.adapters.policies.default import (
    FixedQuantityAveragingPolicy,
    NoAveragingPolicy,
    SpacingCycleOpenPolicy,
    TargetCloseLosingSidePolicy,
)
from dics.domain.value_objects import PositionSide, PositionStatus, PriceUpdate
from tests.conftest import make_cycle, make_position


NOW = datetime.now(UTC)


class TestSpacingCycleOpenPolicy:
    def test_first_cycle_always_opens(self):
        policy = SpacingCycleOpenPolicy(spacing_pct=Decimal("5"))
        assert policy.should_open("BTCUSDT", Decimal("100000"), None) is True

    def test_opens_when_price_moves_above_threshold(self):
        policy = SpacingCycleOpenPolicy(spacing_pct=Decimal("5"))
        last_cycle = make_cycle(poc=Decimal("100000"))

        # Exactly 5% up
        assert policy.should_open("BTCUSDT", Decimal("105000"), last_cycle) is True
        # 5% down
        assert policy.should_open("BTCUSDT", Decimal("95000"), last_cycle) is True
        # 10% move
        assert policy.should_open("BTCUSDT", Decimal("110000"), last_cycle) is True

    def test_no_open_when_price_within_threshold(self):
        policy = SpacingCycleOpenPolicy(spacing_pct=Decimal("5"))
        last_cycle = make_cycle(poc=Decimal("100000"))

        # 4.9% move - not enough
        assert policy.should_open("BTCUSDT", Decimal("104900"), last_cycle) is False
        assert policy.should_open("BTCUSDT", Decimal("95100"), last_cycle) is False
        # No move
        assert policy.should_open("BTCUSDT", Decimal("100000"), last_cycle) is False


class TestNoAveragingPolicy:
    def test_never_averages(self):
        policy = NoAveragingPolicy()
        position = make_position(side=PositionSide.BUY, entry_price=Decimal("100000"))
        update = PriceUpdate(pair="BTCUSDT", price=Decimal("90000"), timestamp=NOW)

        assert policy.should_average_in(position, Decimal("90000"), update) is False

    def test_quantity_is_zero(self):
        policy = NoAveragingPolicy()
        position = make_position(side=PositionSide.BUY, entry_price=Decimal("100000"))

        assert policy.get_quantity(position, Decimal("90000")) == Decimal("0")


class TestFixedQuantityAveragingPolicy:
    def test_buy_averages_when_price_drops(self):
        policy = FixedQuantityAveragingPolicy(trigger_pct=Decimal("2"))
        position = make_position(side=PositionSide.BUY, entry_price=Decimal("100000"))
        update = PriceUpdate(pair="BTCUSDT", price=Decimal("97000"), timestamp=NOW)

        # 3% drop - should average
        assert policy.should_average_in(position, Decimal("97000"), update) is True

    def test_buy_no_average_when_price_rises(self):
        policy = FixedQuantityAveragingPolicy(trigger_pct=Decimal("2"))
        position = make_position(side=PositionSide.BUY, entry_price=Decimal("100000"))
        update = PriceUpdate(pair="BTCUSDT", price=Decimal("103000"), timestamp=NOW)

        # Price up - buy side is winning, don't average
        assert policy.should_average_in(position, Decimal("103000"), update) is False

    def test_buy_no_average_when_drop_too_small(self):
        policy = FixedQuantityAveragingPolicy(trigger_pct=Decimal("2"))
        position = make_position(side=PositionSide.BUY, entry_price=Decimal("100000"))
        update = PriceUpdate(pair="BTCUSDT", price=Decimal("99000"), timestamp=NOW)

        # Only 1% drop - not enough
        assert policy.should_average_in(position, Decimal("99000"), update) is False

    def test_sell_averages_when_price_rises(self):
        policy = FixedQuantityAveragingPolicy(trigger_pct=Decimal("2"))
        position = make_position(side=PositionSide.SELL, entry_price=Decimal("100000"))
        update = PriceUpdate(pair="BTCUSDT", price=Decimal("103000"), timestamp=NOW)

        # 3% rise - sell side losing, should average
        assert policy.should_average_in(position, Decimal("103000"), update) is True

    def test_sell_no_average_when_price_drops(self):
        policy = FixedQuantityAveragingPolicy(trigger_pct=Decimal("2"))
        position = make_position(side=PositionSide.SELL, entry_price=Decimal("100000"))
        update = PriceUpdate(pair="BTCUSDT", price=Decimal("97000"), timestamp=NOW)

        # Price down - sell side winning, don't average
        assert policy.should_average_in(position, Decimal("97000"), update) is False

    def test_quantity_matches_position(self):
        policy = FixedQuantityAveragingPolicy()
        position = make_position(
            side=PositionSide.BUY,
            entry_price=Decimal("100000"),
            quantity=Decimal("0.5"),
        )

        assert policy.get_quantity(position, Decimal("95000")) == Decimal("0.5")


class TestTargetCloseLosingSidePolicy:
    def test_buy_closes_at_breakeven(self):
        policy = TargetCloseLosingSidePolicy(target_pct=Decimal("0"), tolerance_pct=Decimal("0.1"))
        position = make_position(
            side=PositionSide.BUY,
            entry_price=Decimal("100000"),
            status=PositionStatus.OPEN,
        )

        # At avg price - should close
        assert policy.should_close(position, Decimal("100000")) is True
        # Slightly below but within tolerance
        assert policy.should_close(position, Decimal("99910")) is True
        # Too far below
        assert policy.should_close(position, Decimal("99800")) is False

    def test_buy_closes_at_profit_target(self):
        # Close at 1% profit
        policy = TargetCloseLosingSidePolicy(target_pct=Decimal("1"), tolerance_pct=Decimal("0.1"))
        position = make_position(
            side=PositionSide.BUY,
            entry_price=Decimal("100000"),
            status=PositionStatus.OPEN,
        )

        # Target is 101000 (1% above)
        assert policy.get_target_price(position) == Decimal("101000")
        assert policy.should_close(position, Decimal("101000")) is True
        assert policy.should_close(position, Decimal("100000")) is False

    def test_buy_closes_at_loss_target(self):
        # Accept 1% loss to free capital
        policy = TargetCloseLosingSidePolicy(target_pct=Decimal("-1"), tolerance_pct=Decimal("0.1"))
        position = make_position(
            side=PositionSide.BUY,
            entry_price=Decimal("100000"),
            status=PositionStatus.OPEN,
        )

        # Target is 99000 (1% below) - close when price rises to this level
        assert policy.get_target_price(position) == Decimal("99000")
        assert policy.should_close(position, Decimal("99000")) is True
        # Above target - definitely closes
        assert policy.should_close(position, Decimal("100000")) is True
        # Below target - don't close yet, waiting for price to recover
        assert policy.should_close(position, Decimal("98000")) is False

    def test_sell_closes_at_breakeven(self):
        policy = TargetCloseLosingSidePolicy(target_pct=Decimal("0"), tolerance_pct=Decimal("0.1"))
        position = make_position(
            side=PositionSide.SELL,
            entry_price=Decimal("100000"),
            status=PositionStatus.OPEN,
        )

        # At avg price - should close
        assert policy.should_close(position, Decimal("100000")) is True
        # Slightly above but within tolerance
        assert policy.should_close(position, Decimal("100090")) is True
        # Too far above
        assert policy.should_close(position, Decimal("100200")) is False

    def test_sell_closes_at_profit_target(self):
        # Close at 1% profit (price drops 1%)
        policy = TargetCloseLosingSidePolicy(target_pct=Decimal("1"), tolerance_pct=Decimal("0.1"))
        position = make_position(
            side=PositionSide.SELL,
            entry_price=Decimal("100000"),
            status=PositionStatus.OPEN,
        )

        # Target is 99000 (1% below entry)
        assert policy.get_target_price(position) == Decimal("99000")
        assert policy.should_close(position, Decimal("99000")) is True
        assert policy.should_close(position, Decimal("100000")) is False
