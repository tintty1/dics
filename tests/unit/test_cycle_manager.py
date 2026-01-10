"""Unit tests for CycleManager."""

from datetime import datetime
from decimal import Decimal

import pytest

from dics.domain import CycleStatus, PositionSide, PositionStatus, Trade, TradeSide
from dics.core.cycle_manager import CycleManager
from dics.adapters.backtest import InMemoryCycleRepository, InMemoryPositionRepository


@pytest.fixture
def repos():
    return InMemoryCycleRepository(), InMemoryPositionRepository()


@pytest.fixture
def manager(repos):
    return CycleManager(repos[0], repos[1])


class TestCreateCycle:
    """Tests for create_cycle."""

    def test_creates_cycle_with_both_positions(self, manager):
        cycle = manager.create_cycle(
            pair="BTCUSDT",
            poc=Decimal("50000"),
            buy_qty=Decimal("0.1"),
            sell_qty=Decimal("0.1"),
            timestamp=datetime.now(),
        )

        assert cycle.pair == "BTCUSDT"
        assert cycle.poc == Decimal("50000")
        assert cycle.status == CycleStatus.OPEN
        assert cycle.buy_side is not None
        assert cycle.sell_side is not None
        assert cycle.buy_side.side == PositionSide.BUY
        assert cycle.sell_side.side == PositionSide.SELL
        assert cycle.buy_side.status == PositionStatus.VIRTUAL
        assert cycle.sell_side.status == PositionStatus.VIRTUAL

    def test_positions_have_correct_quantities(self, manager):
        cycle = manager.create_cycle(
            pair="BTCUSDT",
            poc=Decimal("50000"),
            buy_qty=Decimal("0.15"),
            sell_qty=Decimal("0.2"),
            timestamp=datetime.now(),
        )

        assert cycle.buy_side.quantity == Decimal("0.15")
        assert cycle.sell_side.quantity == Decimal("0.2")


class TestGetCycles:
    """Tests for cycle retrieval methods."""

    def test_get_open_cycles_returns_only_open(self, manager):
        c1 = manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        c2 = manager.create_cycle(
            "BTCUSDT", Decimal("51000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )

        # Complete c1
        c1.buy_side.status = PositionStatus.PROFIT_TAKEN
        c1.sell_side.status = PositionStatus.CLOSED
        manager.complete_cycle_if_done(c1, datetime.now())

        open_cycles = manager.get_open_cycles("BTCUSDT")
        assert len(open_cycles) == 1
        assert open_cycles[0].id == c2.id

    def test_get_last_cycle_returns_most_recent(self, manager, repos):
        from datetime import timedelta

        t1 = datetime.now()
        t2 = t1 + timedelta(hours=1)

        manager.create_cycle("BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), t1)
        c2 = manager.create_cycle("BTCUSDT", Decimal("51000"), Decimal("0.1"), Decimal("0.1"), t2)

        last = manager.get_last_cycle("BTCUSDT")
        assert last.id == c2.id


class TestPositionLifecycle:
    """Tests for position state transitions."""

    def test_mark_profit_taken(self, manager):
        cycle = manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        position = cycle.buy_side
        ts = datetime.now()

        manager.mark_profit_taken(position, ts)

        assert position.status == PositionStatus.PROFIT_TAKEN
        assert position.closed_at == ts

    def test_mark_position_open(self, manager):
        cycle = manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        position = cycle.sell_side

        manager.mark_position_open(position)

        assert position.status == PositionStatus.OPEN

    def test_mark_position_closed(self, manager):
        cycle = manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        position = cycle.sell_side
        ts = datetime.now()

        manager.mark_position_closed(position, ts)

        assert position.status == PositionStatus.CLOSED
        assert position.closed_at == ts


class TestCompleteCycle:
    """Tests for complete_cycle_if_done."""

    def test_returns_false_when_not_complete(self, manager):
        cycle = manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )

        result = manager.complete_cycle_if_done(cycle, datetime.now())

        assert result is False
        assert cycle.status == CycleStatus.OPEN

    def test_returns_true_and_marks_complete_when_done(self, manager):
        cycle = manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        cycle.buy_side.status = PositionStatus.PROFIT_TAKEN
        cycle.sell_side.status = PositionStatus.CLOSED
        ts = datetime.now()

        result = manager.complete_cycle_if_done(cycle, ts)

        assert result is True
        assert cycle.status == CycleStatus.COMPLETED
        assert cycle.completed_at == ts


class TestAddTrade:
    """Tests for add_trade_to_position."""

    def test_appends_trade_to_position(self, manager):
        cycle = manager.create_cycle(
            "BTCUSDT", Decimal("50000"), Decimal("0.1"), Decimal("0.1"), datetime.now()
        )
        position = cycle.buy_side
        trade = Trade(
            id="t1",
            position_id=position.id,
            pair="BTCUSDT",
            side=TradeSide.SELL,
            price=Decimal("52500"),
            quantity=Decimal("0.1"),
            fee=Decimal("5"),
            fee_asset="USDT",
            executed_at=datetime.now(),
        )

        manager.add_trade_to_position(position, trade)

        assert len(position.trades) == 1
        assert position.trades[0].id == "t1"
