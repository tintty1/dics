"""Unit tests for domain entities."""

from datetime import datetime
from decimal import Decimal

import pytest

from dics.domain import (
    Cycle,
    CycleStatus,
    Position,
    PositionSide,
    PositionStatus,
    Trade,
    TradeSide,
)


class TestTrade:
    """Tests for Trade entity."""

    def test_value_is_price_times_quantity(self):
        trade = Trade(
            id="t1",
            position_id="p1",
            pair="BTCUSDT",
            side=TradeSide.BUY,
            price=Decimal("50000"),
            quantity=Decimal("0.1"),
            fee=Decimal("5"),
            fee_asset="USDT",
            executed_at=datetime.now(),
        )
        assert trade.value == Decimal("5000")


class TestPosition:
    """Tests for Position entity."""

    @pytest.fixture
    def position(self):
        return Position(
            id="p1",
            cycle_id="c1",
            pair="BTCUSDT",
            side=PositionSide.BUY,
            entry_price=Decimal("50000"),
            quantity=Decimal("0.1"),
        )

    def test_avg_price_returns_entry_price_when_no_trades(self, position):
        assert position.avg_price == Decimal("50000")

    def test_avg_price_weighted_average_of_trades(self, position):
        position.trades = [
            Trade(
                id="t1",
                position_id="p1",
                pair="BTCUSDT",
                side=TradeSide.SELL,
                price=Decimal("52000"),
                quantity=Decimal("0.1"),
                fee=Decimal("0"),
                fee_asset="USDT",
                executed_at=datetime.now(),
            ),
            Trade(
                id="t2",
                position_id="p1",
                pair="BTCUSDT",
                side=TradeSide.SELL,
                price=Decimal("54000"),
                quantity=Decimal("0.1"),
                fee=Decimal("0"),
                fee_asset="USDT",
                executed_at=datetime.now(),
            ),
        ]
        assert position.avg_price == Decimal("53000")

    def test_total_quantity_returns_quantity_when_no_trades(self, position):
        assert position.total_quantity == Decimal("0.1")

    def test_total_quantity_sums_trade_quantities(self, position):
        position.trades = [
            Trade(
                id="t1",
                position_id="p1",
                pair="BTCUSDT",
                side=TradeSide.SELL,
                price=Decimal("52000"),
                quantity=Decimal("0.1"),
                fee=Decimal("0"),
                fee_asset="USDT",
                executed_at=datetime.now(),
            ),
            Trade(
                id="t2",
                position_id="p1",
                pair="BTCUSDT",
                side=TradeSide.SELL,
                price=Decimal("54000"),
                quantity=Decimal("0.05"),
                fee=Decimal("0"),
                fee_asset="USDT",
                executed_at=datetime.now(),
            ),
        ]
        assert position.total_quantity == Decimal("0.15")

    @pytest.mark.parametrize(
        "status,expected",
        [
            (PositionStatus.VIRTUAL, False),
            (PositionStatus.OPEN, False),
            (PositionStatus.PROFIT_TAKEN, True),
            (PositionStatus.CLOSED, True),
            (PositionStatus.CLOSED_MANUAL, True),
        ],
    )
    def test_is_closed(self, position, status, expected):
        position.status = status
        assert position.is_closed == expected


class TestCycle:
    """Tests for Cycle entity."""

    def test_is_complete_false_when_missing_positions(self):
        cycle = Cycle(
            id="c1",
            pair="BTCUSDT",
            poc=Decimal("50000"),
            created_at=datetime.now(),
        )
        assert cycle.is_complete is False

    def test_is_complete_false_when_positions_not_closed(self):
        cycle = Cycle(
            id="c1",
            pair="BTCUSDT",
            poc=Decimal("50000"),
            created_at=datetime.now(),
            buy_side=Position(
                id="p1",
                cycle_id="c1",
                pair="BTCUSDT",
                side=PositionSide.BUY,
                entry_price=Decimal("50000"),
                quantity=Decimal("0.1"),
                status=PositionStatus.VIRTUAL,
            ),
            sell_side=Position(
                id="p2",
                cycle_id="c1",
                pair="BTCUSDT",
                side=PositionSide.SELL,
                entry_price=Decimal("50000"),
                quantity=Decimal("0.1"),
                status=PositionStatus.VIRTUAL,
            ),
        )
        assert cycle.is_complete is False

    def test_is_complete_true_when_both_closed(self):
        cycle = Cycle(
            id="c1",
            pair="BTCUSDT",
            poc=Decimal("50000"),
            created_at=datetime.now(),
            buy_side=Position(
                id="p1",
                cycle_id="c1",
                pair="BTCUSDT",
                side=PositionSide.BUY,
                entry_price=Decimal("50000"),
                quantity=Decimal("0.1"),
                status=PositionStatus.PROFIT_TAKEN,
            ),
            sell_side=Position(
                id="p2",
                cycle_id="c1",
                pair="BTCUSDT",
                side=PositionSide.SELL,
                entry_price=Decimal("50000"),
                quantity=Decimal("0.1"),
                status=PositionStatus.CLOSED,
            ),
        )
        assert cycle.is_complete is True
