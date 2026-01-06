"""Unit tests for CycleManager"""

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest

from dics.core.cycle_manager import CycleManager
from dics.domain.value_objects import CycleStatus, PositionSide, PositionStatus
from tests.conftest import make_cycle, make_poc


@pytest.fixture
def cycle_repo():
    return Mock()


@pytest.fixture
def position_repo():
    return Mock()


@pytest.fixture
def manager(cycle_repo, position_repo):
    return CycleManager(cycle_repo, position_repo)


class TestCreateCycle:
    def test_creates_cycle_with_virtual_positions(self, manager, cycle_repo, position_repo):
        poc = make_poc(Decimal("100000"))

        cycle = manager.create_cycle(
            pair="BTCUSDT",
            poc=poc,
            buy_quantity=Decimal("0.1"),
            sell_quantity=Decimal("0.1"),
            reserved_base=Decimal("0.1"),
            reserved_quote=Decimal("10000"),
            timestamp=datetime.now(UTC),
        )

        assert cycle.pair == "BTCUSDT"
        assert cycle.poc == Decimal("100000")
        assert cycle.status == CycleStatus.OPEN
        assert cycle.buy_side.status == PositionStatus.VIRTUAL
        assert cycle.sell_side.status == PositionStatus.VIRTUAL
        assert cycle.buy_side.side == PositionSide.BUY
        assert cycle.sell_side.side == PositionSide.SELL
        assert cycle.reserved_base == Decimal("0.1")
        assert cycle.reserved_quote == Decimal("10000")

        cycle_repo.save.assert_called_once()
        assert position_repo.save.call_count == 2


class TestRecordProfitTaken:
    def test_buy_side_records_quote_profit(self, manager: CycleManager, position_repo):
        cycle = make_cycle()
        position = cycle.buy_side

        result = manager.record_profit_taken(position, Decimal("500"))

        assert result.status == PositionStatus.PROFIT_TAKEN
        assert result.profit_quote == Decimal("500")
        position_repo.update.assert_called_once()

    def test_sell_side_records_base_profit(self, manager, position_repo):
        cycle = make_cycle()
        position = cycle.sell_side

        result = manager.record_profit_taken(position, Decimal("0.005"))

        assert result.status == PositionStatus.PROFIT_TAKEN
        assert result.profit_base == Decimal("0.005")


class TestCycleCompletion:
    def test_complete_when_both_sides_closed(self, manager: CycleManager, cycle_repo):
        cycle = make_cycle()
        cycle.buy_side.status = PositionStatus.PROFIT_TAKEN
        cycle.sell_side.status = PositionStatus.CLOSED_BREAKEVEN

        # Need to make buy_side not awaiting breakeven
        cycle.buy_side.status = PositionStatus.CLOSED_BREAKEVEN

        result = manager.complete_cycle_if_done(cycle, datetime.now(UTC))

        assert result is not None
        assert result.status == CycleStatus.COMPLETED
        cycle_repo.update.assert_called_once()

    def test_not_complete_when_side_still_open(self, manager, cycle_repo):
        cycle = make_cycle()
        cycle.buy_side.status = PositionStatus.PROFIT_TAKEN
        # sell_side still VIRTUAL

        result = manager.complete_cycle_if_done(cycle, datetime.now(UTC))

        assert result is None
        cycle_repo.update.assert_not_called()
