"""Shared test fixtures and mocks"""

from datetime import UTC, datetime
from decimal import Decimal

from dics.domain.entities import Cycle, Inventory, Position
from dics.domain.value_objects import (
    CycleStatus,
    POC,
    PositionSide,
    PositionStatus,
    TradeData,
)


def make_poc(price: Decimal = Decimal("100000")) -> POC:
    now = datetime.now(UTC)
    return POC(
        price=price,
        calculated_at=now,
        lookback_start=now,
        lookback_end=now,
        volume=Decimal("100"),
    )


def make_inventory(
    pair: str = "BTCUSDT",
    base: Decimal = Decimal("1"),
    quote: Decimal = Decimal("100000"),
) -> Inventory:
    return Inventory(
        id="inv-1",
        pair=pair,
        base_asset="BTC",
        quote_asset="USDT",
        base_total=base,
        quote_total=quote,
        base_reserve=Decimal("0.1"),
        quote_reserve=Decimal("10000"),
    )


def make_cycle(
    pair: str = "BTCUSDT",
    poc: Decimal = Decimal("100000"),
    status: CycleStatus = CycleStatus.OPEN,
    reserved_base: Decimal = Decimal("0.1"),
    reserved_quote: Decimal = Decimal("10000"),
) -> Cycle:
    buy_pos = Position(
        id="pos-buy-1",
        cycle_id="cycle-1",
        side=PositionSide.BUY,
        entry_price=poc,
        quantity=Decimal("0.1"),
        status=PositionStatus.VIRTUAL,
    )
    sell_pos = Position(
        id="pos-sell-1",
        cycle_id="cycle-1",
        side=PositionSide.SELL,
        entry_price=poc,
        quantity=Decimal("0.1"),
        status=PositionStatus.VIRTUAL,
    )
    return Cycle(
        id="cycle-1",
        pair=pair,
        poc=poc,
        created_at=datetime.now(UTC),
        status=status,
        buy_side=buy_pos,
        sell_side=sell_pos,
        reserved_base=reserved_base,
        reserved_quote=reserved_quote,
    )


def make_trades(prices: list[Decimal]) -> list[TradeData]:
    """Create trade data for POC calculation"""
    now = datetime.now(UTC)
    return [TradeData(price=p, quantity=Decimal("1"), timestamp=now) for p in prices]


def make_position(
    side: PositionSide = PositionSide.BUY,
    entry_price: Decimal = Decimal("100000"),
    quantity: Decimal = Decimal("0.1"),
    status: PositionStatus = PositionStatus.VIRTUAL,
) -> Position:
    return Position(
        id="pos-1",
        cycle_id="cycle-1",
        side=side,
        entry_price=entry_price,
        quantity=quantity,
        status=status,
    )
